"""Evaluate canonical acoustic paths for player and future world audio listeners."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from math import dist, floor, inf
from typing import Literal

from .protocol_models.audio import ElevatorAcousticPhase
from .protocol_models.spaces import WallStructure, crossing_elevation
from .structure_service import StructureService

OPEN_AIR_LOWPASS_HZ = 20_000.0
ENDPOINT_GRAZE_STRENGTH = 0.5


@dataclass(frozen=True)
class AcousticPoint:
    """A world sound source or listener, independent of a connected browser."""

    x: float
    y: float
    z: float
    acoustic_zone_id: str


@dataclass(frozen=True)
class AcousticMix:
    """Geometry transmission, before distance fades and device audio rendering."""

    gain: float = 1.0
    lowpass_hz: float = OPEN_AIR_LOWPASS_HZ

    def combine(self, other: AcousticMix) -> AcousticMix:
        """Multiply independent barriers and retain the stronger muffling."""
        return AcousticMix(
            self.gain * other.gain, min(self.lowpass_hz, other.lowpass_hz)
        )


@dataclass(frozen=True)
class EnclosurePlan:
    """One sampled enclosure barrier and its optional animation timeline."""

    zone_id: str
    sound_transmission: float
    occlusion_lowpass_hz: float
    strength: float
    phase: ElevatorAcousticPhase | None = None


@dataclass(frozen=True)
class AcousticEnclosure:
    """The material and committed opening state of a package-owned enclosure."""

    sound_transmission: float
    occlusion_lowpass_hz: float
    is_open: bool = False
    phase_state: Literal["opening", "arriving", "closing"] | None = None

    def __post_init__(self) -> None:
        """Accept only material values that the shared acoustic plan can project."""
        if not 0 <= self.sound_transmission <= 1:
            raise ValueError("Enclosure transmission must be between zero and one.")
        if not 20 <= self.occlusion_lowpass_hz <= OPEN_AIR_LOWPASS_HZ:
            raise ValueError(
                "Enclosure low-pass cutoff must be between 20 and 20000 Hz."
            )

    def sample(
        self, zone_id: str, phase: ElevatorAcousticPhase | None
    ) -> EnclosurePlan:
        """Combine committed material with a matching live door phase."""
        strength = 0.0 if self.is_open else 1.0
        if phase is not None and phase.state == self.phase_state:
            progress = min(1.0, phase.elapsedMs / phase.durationMs)
            strength = progress if phase.state == "closing" else 1 - progress
        else:
            phase = None
        return EnclosurePlan(
            zone_id, self.sound_transmission, self.occlusion_lowpass_hz, strength, phase
        )


@dataclass(frozen=True)
class AcousticPlan:
    """A fixed wall path plus enclosure factors the device can interpolate locally."""

    walls: AcousticMix
    barriers: tuple[EnclosurePlan, ...]

    def evaluate(self) -> AcousticMix:
        """Sample the already resolved path without tracing its walls again."""
        mix = self.walls
        for barrier in self.barriers:
            mix = mix.combine(
                barrier_mix(
                    barrier.sound_transmission,
                    barrier.occlusion_lowpass_hz,
                    barrier.strength,
                )
            )
        return mix

    @property
    def can_transmit(self) -> bool:
        """Return whether this resolved path has nonzero transmission."""
        return self.evaluate().gain > 0


def barrier_mix(
    transmission: float, lowpass_hz: float, strength: float = 1
) -> AcousticMix:
    """Blend a partially encountered barrier using the shared acoustic curve."""
    amount = max(0, min(1, strength))
    cutoff = max(20, min(OPEN_AIR_LOWPASS_HZ, lowpass_hz))
    return AcousticMix(
        1 - amount * (1 - max(0, min(1, transmission))),
        OPEN_AIR_LOWPASS_HZ * (cutoff / OPEN_AIR_LOWPASS_HZ) ** amount,
    )


class AcousticEvaluator:
    """Evaluate walls and sampled enclosures for a coherent listener projection."""

    def __init__(
        self,
        structures: StructureService,
        enclosures: Mapping[str, EnclosurePlan],
    ) -> None:
        """Use the world's wall index and enclosure plans from one sampling instant."""
        self._structures = structures
        self._enclosures = enclosures

    def plan(self, listener: AcousticPoint, source: AcousticPoint) -> AcousticPlan:
        """Project geometry once and preserve enclosure timing for interpolation."""
        barriers = (
            ()
            if listener.acoustic_zone_id == source.acoustic_zone_id
            else tuple(
                self._enclosures.get(
                    zone, EnclosurePlan(zone, 0, OPEN_AIR_LOWPASS_HZ, 1)
                )
                for zone in (listener.acoustic_zone_id, source.acoustic_zone_id)
                if not zone.startswith("floor:")
            )
        )
        return AcousticPlan(self.wall_mix(listener, source), barriers)

    def hearing_plan(
        self, listener: AcousticPoint, source: AcousticPoint, hearing_radius: float
    ) -> AcousticPlan | None:
        """Resolve a listener's eligible path, excluding distant sources before tracing."""
        if not self.in_hearing_range(listener, source, hearing_radius):
            return None
        plan = self.plan(listener, source)
        return plan if plan.can_transmit else None

    @staticmethod
    def in_hearing_range(
        listener: AcousticPoint, source: AcousticPoint, hearing_radius: float
    ) -> bool:
        """Apply the shared spherical hearing range before path tracing or cache use."""
        return (
            dist((listener.x, listener.y, listener.z), (source.x, source.y, source.z))
            <= hearing_radius
        )

    def evaluate(self, listener: AcousticPoint, source: AcousticPoint) -> AcousticMix:
        """Return current path gain and filtering for any two world positions."""
        return self.plan(listener, source).evaluate()

    def can_transmit(self, listener: AcousticPoint, source: AcousticPoint) -> bool:
        """Allow subscriptions only across paths with nonzero transmission."""
        return self.plan(listener, source).can_transmit

    def wall_mix(self, listener: AcousticPoint, source: AcousticPoint) -> AcousticMix:
        """Trace reciprocal rays between world positions, preserving grazes and closed corners.

        Each half-cell wall plane is met at the ray's interpolated elevation,
        so sound passes above or below a wall whose span does not include it.
        """
        if not self._structures.has_wall_edges:
            return AcousticMix()
        # Math.round in the browser rounds negative halves toward positive infinity.
        x, y = floor(listener.x + 0.5), floor(listener.y + 0.5)
        end_x, end_y = floor(source.x + 0.5), floor(source.y + 0.5)
        # Round only to choose cells. A rider can stand anywhere along a step,
        # so the ray starts and ends at the actual positions inside those cells.
        step_x = (end_x > x) - (end_x < x)
        step_y = (end_y > y) - (end_y < y)
        dx, dy = source.x - listener.x, source.y - listener.y
        delta_x = 1 / abs(dx) if step_x else inf
        delta_y = 1 / abs(dy) if step_y else inf
        next_x = (x + step_x * 0.5 - listener.x) / dx if step_x else inf
        next_y = (y + step_y * 0.5 - listener.y) / dy if step_y else inf
        mix = AcousticMix()

        def elevation(orientation: str, line_x: int, line_y: int) -> float:
            if listener.z == source.z:
                return listener.z
            if orientation == "vertical":
                start, end, line = listener.x, source.x, line_x
            else:
                start, end, line = listener.y, source.y, line_y
            return crossing_elevation(
                start * 10, end * 10, listener.z * 10, source.z * 10, line * 10 - 5
            )

        def edge(
            orientation: str, line_x: int, line_y: int, z: float | None = None
        ) -> WallStructure | None:
            return self._structures.acoustic_wall_at(
                elevation(orientation, line_x, line_y) if z is None else z,
                orientation,
                line_x,
                line_y,
            )

        def wall_mix(wall: WallStructure | None, strength: float = 1) -> AcousticMix:
            return (
                barrier_mix(wall.soundTransmission, wall.occlusionLowpassHz, strength)
                if wall
                else AcousticMix()
            )

        def corner_mix(
            vertical: WallStructure | None,
            horizontal: WallStructure | None,
            other_vertical: WallStructure | None,
            other_horizontal: WallStructure | None,
        ) -> AcousticMix:
            closed = vertical is not None and horizontal is not None
            return wall_mix(
                vertical, 1 if closed or other_vertical else ENDPOINT_GRAZE_STRENGTH
            ).combine(
                wall_mix(
                    horizontal,
                    1 if closed or other_horizontal else ENDPOINT_GRAZE_STRENGTH,
                )
            )

        while (x, y) != (end_x, end_y):
            # An endpoint on a half-cell plane belongs to the positive cell.
            # Do not take another corner step along an already finished axis.
            if x == end_x:
                next_x = inf
            if y == end_y:
                next_y = inf
            corner = abs(next_x - next_y) < 1e-10
            if not corner and next_x < next_y:
                mix = mix.combine(wall_mix(edge("vertical", x + (step_x > 0), y)))
                x += step_x
                next_x += delta_x
            elif not corner and next_y < next_x:
                mix = mix.combine(wall_mix(edge("horizontal", x, y + (step_y > 0))))
                y += step_y
                next_y += delta_y
            else:
                # Every edge meeting at the corner shares the corner's elevation.
                z = elevation("vertical", x + (step_x > 0), y)
                vertical = edge("vertical", x + (step_x > 0), y, z)
                horizontal = edge("horizontal", x, y + (step_y > 0), z)
                far_vertical = edge("vertical", x + (step_x > 0), y + step_y, z)
                far_horizontal = edge("horizontal", x + step_x, y + (step_y > 0), z)
                near = corner_mix(vertical, horizontal, far_vertical, far_horizontal)
                far = corner_mix(far_vertical, far_horizontal, vertical, horizontal)
                mix = mix.combine(
                    AcousticMix(
                        min(near.gain, far.gain), min(near.lowpass_hz, far.lowpass_hz)
                    )
                )
                x += step_x
                y += step_y
                next_x += delta_x
                next_y += delta_y
            if mix.gain <= 0:
                return mix
        return mix
