"""Questions a rule puts to the person who caused it, answered through item views.

Choose and Ask open an ordinary item interaction view for the actor and wait
for one answer without holding the world gate. A person has at most one open
question. Closing the view by any path, such as Escape, walking away, the item
going away, another menu opening, disconnecting or a restore, cancels it, and
the firing stops rather than going on with an invented answer.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
import math
from typing import TYPE_CHECKING
import uuid

from ..client import ClientConnection, ItemSession
from .choices import ChoiceCandidate, resolve_selection
from ..models import (
    InteractionAction,
    ItemInteractionPacket,
    ItemInteractionResultPacket,
    ItemInteractionRow,
    ItemInteractionView,
)

if TYPE_CHECKING:
    from .registry import RuleContext

PREFIX = "prompt."
# An unanswered question closes after this long, so a firing never waits forever.
TIMEOUT_SECONDS = 300
MAX_CHOICES = 100
MAX_ANSWER_LENGTH = 500
# Numbers players type, and an Ask's limits, stay within this.
NUMBER_LIMIT = 1_000_000_000
MIN_STEP = 0.000001


class ChoiceUnavailable(ValueError):
    """An offered entity stopped being eligible while its question was open."""


@dataclass
class _Question:
    ctx: RuleContext
    token: str
    item_id: str
    answer: asyncio.Future[str | None]
    accept: Callable[[str], str]
    session_id: str = ""


def number_text(value: float) -> str:
    """Write a number as players read it: 3 rather than 3.0."""
    return str(int(value)) if value.is_integer() else repr(value)


class RulePrompts:
    """Each connection's one open rule question and its answer."""

    def __init__(self, runtime) -> None:
        self.runtime = runtime
        self._open: dict[str, _Question] = {}

    @staticmethod
    def owns(action: InteractionAction) -> bool:
        """Whether a view action answers or cancels a rule question."""
        return action.id.startswith(PREFIX)

    async def choose(
        self,
        ctx: RuleContext,
        prompt: str,
        choices: list[str],
        default: str,
        *,
        dynamic: list[ChoiceCandidate] | None = None,
    ) -> str | None:
        """Offer `choices` to the actor; the chosen one, or None if not answered."""
        token = uuid.uuid4().hex
        offered = {choice.key: choice for choice in dynamic or []}
        entries = (
            [(choice.key, choice.label, choice.key) for choice in dynamic]
            if dynamic is not None
            else [(str(index), choice, choice) for index, choice in enumerate(choices)]
        )
        rows = [
            ItemInteractionRow(
                id=identifier,
                label=label,
                tooltip="",
                action=InteractionAction(
                    id=PREFIX + "answer", data={"token": token, "value": value}
                ),
            )
            for identifier, label, value in entries
        ]
        focus = next((r.id for r in rows if r.label == default), "")
        view = ItemInteractionView(
            id="rules.prompt.choose",
            kind="list",
            title=prompt,
            rows=rows,
            focus=focus,
            back=self._cancel(token),
        )

        def accept(value: str) -> str:
            if dynamic is not None:
                selected = offered.get(value)
                if selected is None:
                    raise ValueError("Choose one of the offered answers.")
                ctx.selection = selected.selection
                if resolve_selection(ctx, selected.selection.kind) is None:
                    ctx.selection = None
                    raise ChoiceUnavailable(
                        "That choice is no longer available. Please use the item again."
                    )
                if selected.selection.kind == "sound":
                    return f"sound:{selected.selection.id}"
                return selected.label
            if value not in choices:
                raise ValueError("Choose one of the offered answers.")
            return value

        return await self._ask(ctx, token, view, accept)

    async def ask(
        self,
        ctx: RuleContext,
        prompt: str,
        accept: Callable[[str], str],
        max_length: int,
    ) -> str | None:
        """Ask the actor to type an answer `accept` checks; None if not answered."""
        token = uuid.uuid4().hex
        view = ItemInteractionView(
            id="rules.prompt.ask",
            kind="text",
            title=prompt,
            label=prompt,
            maxLength=max_length,
            submitLabel="Answer",
            submit=InteractionAction(id=PREFIX + "answer", data={"token": token}),
            back=self._cancel(token),
        )
        return await self._ask(ctx, token, view, accept)

    @staticmethod
    def _cancel(token: str) -> InteractionAction:
        return InteractionAction(id=PREFIX + "cancel", data={"token": token})

    async def _ask(
        self,
        ctx: RuleContext,
        token: str,
        view: ItemInteractionView,
        accept: Callable[[str], str],
    ) -> str | None:
        actor = ctx.actor
        if actor is None or actor.id in self._open:
            return None
        question = _Question(
            ctx, token, ctx.item.id, asyncio.get_running_loop().create_future(), accept
        )
        self._open[actor.id] = question
        try:
            # A fresh item session for the view, with the usual reach and
            # permission checks, known before the person can answer.
            session_id = await self.runtime.item_sessions.open(
                actor,
                ctx.item.id,
                "interaction",
                accepts_interaction=True,
                renew=True,
            )
            if session_id is None:
                return None
            question.session_id = session_id
            await self.runtime.delivery.send(
                actor,
                ItemInteractionResultPacket(
                    type="item_interaction_result",
                    itemId=ctx.item.id,
                    ok=True,
                    view=view,
                    sessionId=session_id,
                    sessionKind="interaction",
                ),
            )

            async def answered() -> str | None:
                try:
                    return await asyncio.wait_for(question.answer, TIMEOUT_SECONDS)
                except TimeoutError:
                    await self._close(actor, question, "The question timed out.")
                    return None

            answer = (
                await ctx.pause(answered())
                if ctx.pause is not None
                else await answered()
            )
            # Recheck after resuming: the rule, its author and the person.
            if self._stale(question) is not None:
                return None
            return answer
        finally:
            if self._open.get(actor.id) is question:
                del self._open[actor.id]

    def _stale(self, question: _Question) -> str | None:
        """Why a question's firing can no longer go on, or None."""
        engine = self.runtime.rules
        actor = question.ctx.actor
        if actor is None or not engine._live(actor):
            return "the person left."
        return engine._still_current(question.ctx)

    async def recheck(self, item_id: str) -> None:
        """Close questions whose rule was removed, turned off or changed."""
        for client_id, question in list(self._open.items()):
            if question.item_id != item_id or self._stale(question) is None:
                continue
            client = question.ctx.actor
            if client is not None and self._open.get(client_id) is question:
                await self._close(
                    client, question, "This question is no longer available."
                )

    async def _close(
        self, client: ClientConnection, question: _Question, reason: str
    ) -> None:
        """Close a question's view, telling the person why."""
        closed = await self.runtime.item_sessions.close(
            client, expected_id=question.session_id, reason=reason
        )
        if closed is not None:
            await self.runtime.delivery.send(client, closed)

    def session_closed(self, client: ClientConnection, session: ItemSession) -> None:
        """Cancel the question shown in a session that just closed."""
        question = self._open.get(client.id)
        if question is not None and question.session_id == session.id:
            if not question.answer.done():
                question.answer.set_result(None)

    async def respond(
        self, client: ClientConnection, packet: ItemInteractionPacket
    ) -> None:
        """Take an answer or cancellation for the client's open question."""
        question = self._open.get(client.id)
        session = client.item_session
        current = (
            question is not None
            and not question.answer.done()
            and packet.action.data.get("token") == question.token
            and session is not None
            and session.id == question.session_id
            and packet.sessionId == session.id
            and packet.itemId == question.item_id
        )

        async def finish(ok: bool, message: str = "", close: bool = True) -> None:
            await self.runtime.delivery.send(
                client,
                ItemInteractionResultPacket(
                    type="item_interaction_result",
                    itemId=packet.itemId,
                    requestId=packet.requestId,
                    sessionId=packet.sessionId,
                    ok=ok,
                    close=close,
                    message=message,
                ),
            )

        if not current or question is None or session is None:
            await finish(False, "This question has ended.")
            return
        if self._stale(question) is not None:
            await self.runtime.item_sessions.close(
                client, expected_id=session.id, notify=False
            )
            await finish(False, "This question is no longer available.")
            return
        if packet.action.id == PREFIX + "answer":
            raw = packet.action.data.get("value", packet.value or "")
            try:
                value = question.accept(raw)
            except ChoiceUnavailable as exc:
                await self.runtime.item_sessions.close(
                    client, expected_id=session.id, notify=False
                )
                await finish(False, str(exc))
                return
            except ValueError as exc:
                await finish(False, str(exc), close=False)
                return
            question.answer.set_result(value)
        await self.runtime.item_sessions.close(
            client, expected_id=session.id, notify=False
        )
        if not question.answer.done():
            question.answer.set_result(None)
        await finish(True)


def text_answer(min_length: int, max_length: int) -> Callable[[str], str]:
    """Accept typed text of a length within the limits."""

    def accept(value: str) -> str:
        if not min_length <= len(value) <= max_length:
            raise ValueError(f"Enter {min_length} to {max_length} characters.")
        return value

    return accept


def number_limits(
    minimum: float | None, maximum: float | None, step: float | None
) -> str | None:
    """Why an Ask's number limits leave no sensible answer, or None."""
    for label, value in (("Minimum", minimum), ("Maximum", maximum), ("Step", step)):
        if value is not None and not (
            math.isfinite(value) and abs(value) <= NUMBER_LIMIT
        ):
            return f"{label} must be from -1,000,000,000 to 1,000,000,000."
    if step is not None and step < MIN_STEP:
        return "Step must be at least 0.000001."
    low = -NUMBER_LIMIT if minimum is None else minimum
    high = NUMBER_LIMIT if maximum is None else maximum
    if low > high:
        return "Minimum is above Maximum, so no answer fits."
    if step is not None and minimum is None:
        # Multiples of the step from 0 must reach into the range.
        first = math.ceil(Decimal(str(low)) / Decimal(str(step))) * Decimal(str(step))
        if first > Decimal(str(high)):
            return "No multiple of Step lies between Minimum and Maximum."
    return None


def number_answer(
    minimum: float | None, maximum: float | None, step: float | None
) -> Callable[[str], str]:
    """Accept a typed finite number within the limits and step, as `number_limits` allows.

    The step is checked in decimal, so 0.1 steps accept 0.3 exactly.
    """
    low = max(-NUMBER_LIMIT, -NUMBER_LIMIT if minimum is None else minimum)
    high = min(NUMBER_LIMIT, NUMBER_LIMIT if maximum is None else maximum)
    base = Decimal(str(minimum)) if minimum is not None else Decimal(0)

    def accept(value: str) -> str:
        try:
            number = float(value.strip())
            exact = Decimal(value.strip())
        except (ValueError, InvalidOperation) as exc:
            raise ValueError("Enter a number.") from exc
        if not math.isfinite(number):
            raise ValueError("Enter a number.")
        if not low <= number <= high:
            raise ValueError(
                f"Enter a number from {number_text(low)} to {number_text(high)}."
            )
        if step is not None and (exact - base) % Decimal(str(step)) != 0:
            raise ValueError(
                f"Enter a number in steps of {number_text(step)} from {number_text(float(base))}."
            )
        return number_text(number)

    return accept
