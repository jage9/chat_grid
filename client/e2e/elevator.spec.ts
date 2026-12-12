import { expect } from '@playwright/test';
import { login, pressUntil, register, status, step, watch, test } from './grid';

type Stop = { id: string; z: number };
type Elevator = { id: string; stops: Stop[]; live?: { state: string; controls?: { options: { id: string; label: string }[] } } };

test('a builder creates an elevator and a rider calls it, boards, chooses a stop and steps out', async ({ browser }) => {
  // The car starts at 80 after the stop edits, so it rides down to the rider first.
  test.setTimeout(90_000);
  const builder = await browser.newPage();
  const rider = await browser.newPage();
  const builderApp = await watch(builder);
  const riderApp = await watch(rider);
  // The editor test demotes tester earlier in the run, so the other admin builds.
  await login(builder, 'helper');

  // Spawn is on the south edge: build one square north, then step back so later tests start where they expect.
  await step(builder, builderApp, 'ArrowUp');
  await builder.keyboard.press('Shift+W');
  await pressUntil(builder, 'e', /^Elevators/);
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toContainText('Add elevator');
  await builder.keyboard.press('Enter');
  await pressUntil(builder, 'c', /^Create elevator/);
  await builder.keyboard.press('Enter');
  await expect.poll(() => builderApp.received('elevator_upsert').length).toBeGreaterThan(0);
  const id = (builderApp.received('elevator_upsert').at(-1)!.elevator as Elevator).id;
  const saved = () => builderApp.received('elevator_upsert').map(p => p.elevator as Elevator).filter(e => e.id === id).at(-1)!;
  // A new elevator has one stop, where the builder stands.
  expect(saved().stops.map(stop => stop.z)).toEqual([0]);

  // The editor ignores Enter until it finishes inspecting the newly saved elevator.
  await expect.poll(() => builderApp.received('elevator_authoring_result').at(-1))
    .toMatchObject({ action: 'inspect', elevatorId: id, ok: true });
  await pressUntil(builder, 's', 'Stops');
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toHaveText(/^Stops, 1\. .*, 0, 1, 0$/);
  // Raise the first stop to 80 by typing its Z.
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toHaveText('Stop 1, Name, none');
  await pressUntil(builder, 'z', 'Z, 0');
  await builder.keyboard.press('Enter');
  await builder.keyboard.type('80');
  await builder.keyboard.press('Enter');
  await expect.poll(() => saved().stops.map(stop => stop.z)).toEqual([80]);
  // Escape closes the entire editor if the save reply is still pending after the broadcast.
  await expect(status(builder)).toHaveText('80');
  await builder.keyboard.press('Escape');
  // Add a second stop at the builder's square and raise it to 40.
  await pressUntil(builder, 'a', 'Add stop');
  await builder.keyboard.press('Enter');
  await expect.poll(() => saved().stops.map(stop => stop.z)).toEqual([80, 0]);
  await pressUntil(builder, 'ArrowDown', /^2\. /);
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toHaveText('Stop 2, Name, none');
  await pressUntil(builder, 'z', 'Z, 0');
  await builder.keyboard.press('Enter');
  await builder.keyboard.type('40');
  await builder.keyboard.press('Enter');
  await expect.poll(() => saved().stops.map(stop => stop.z)).toEqual([80, 40]);
  await expect(status(builder)).toHaveText('40');
  await builder.keyboard.press('Escape');
  // Add the builder's own square at the end, then reorder with Alt+arrows.
  await pressUntil(builder, 'a', 'Add stop');
  await builder.keyboard.press('Enter');
  await expect.poll(() => saved().stops.map(stop => stop.z)).toEqual([80, 40, 0]);
  await pressUntil(builder, 'ArrowDown', /^3\. /);
  await builder.keyboard.press('Alt+ArrowUp');
  await expect.poll(() => saved().stops.map(stop => stop.z)).toEqual([80, 0, 40]);
  // The list stays open with the moved stop selected, so it can move again.
  await expect(status(builder)).toHaveText(/^2\. .*, 0$/);
  await builder.keyboard.press('Alt+ArrowUp');
  await expect.poll(() => saved().stops.map(stop => stop.z)).toEqual([0, 80, 40]);
  await expect(status(builder)).toHaveText(/^1\. .*, 0$/);
  await pressUntil(builder, 'ArrowDown', /^2\. /);
  await builder.keyboard.press('Alt+ArrowDown');
  await expect.poll(() => saved().stops.map(stop => stop.z)).toEqual([0, 40, 80]);
  await expect(status(builder)).toHaveText(/^3\. .*, 80$/);
  // Name the middle stop; the rider's chooser announces it by that name.
  await pressUntil(builder, 'ArrowUp', /^2\. /);
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toHaveText('Stop 2, Name, none');
  await builder.keyboard.press('Enter');
  // Typing presses a real Space, which goes into the name rather than reading help.
  await builder.keyboard.type('West Entrance');
  await expect(status(builder)).not.toContainText('Announce this stop');
  await builder.keyboard.press('Enter');
  await expect.poll(() => (saved().stops as (Stop & { name?: string })[]).map(stop => stop.name ?? '')).toEqual(['', 'West Entrance', '']);
  // Back on the property list, Space reads the selected row's help.
  // Wait for the list to show the saved name before asking for help.
  await expect(status(builder)).toContainText('West Entrance');
  await builder.keyboard.press('Space');
  await expect(status(builder)).toContainText('Announce this stop by a name');
  const elevator = saved();
  // Out through the stop page, the stop list, the elevator, the list and World Builder.
  for (let i = 0; i < 5; i++) await builder.keyboard.press('Escape');
  await expect(builder.locator('#gameCanvas')).toBeFocused();
  await step(builder, builderApp, 'ArrowDown');

  // A new account each run, since a rider is left on the upper floor.
  await register(rider, `rider${Date.now() % 100000}`);
  const me = riderApp.received('welcome')[0].id;
  const car = () => (riderApp.received('elevator_upsert').map(p => p.elevator as Elevator)
    .filter(e => e.id === elevator.id).at(-1));
  await step(rider, riderApp, 'ArrowUp');

  // Use calls the car to this stop and opens it, then boards once the door is open.
  await rider.keyboard.press('Enter');
  await expect.poll(() => riderApp.sent('elevator_use').at(-1)).toMatchObject({ elevatorId: elevator.id });
  await expect.poll(() => car()?.live?.state, { timeout: 15_000 }).toBe('door_open');
  await rider.keyboard.press('Enter');
  await expect.poll(() => riderApp.received('elevator_status').at(-1)?.event).toBe('entered');

  // Three stops open the stop chooser; pick the middle one.
  const second = elevator.stops.find(stop => stop.z === 40)!;
  await expect.poll(() => car()?.live?.controls?.options.length ?? 0).toBeGreaterThan(0);
  const label = car()!.live!.controls!.options.find(option => option.id === second.id)!.label;
  expect(label).toMatch(/^West Entrance, /);
  await pressUntil(rider, 'ArrowDown', new RegExp(label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')));
  await rider.keyboard.press('Enter');
  expect(riderApp.sent('elevator_select_stop').at(-1)).toMatchObject({ elevatorId: elevator.id, stopId: second.id });

  // The car travels and opens on the chosen stop; Use steps out onto its floor.
  await expect.poll(() => riderApp.received('elevator_status').at(-1)?.event, { timeout: 30_000 }).toBe('arrived');
  await expect.poll(() => car()?.live?.state, { timeout: 15_000 }).toBe('door_open');
  await rider.keyboard.press('Enter');
  await expect.poll(() => riderApp.received('update_position').filter(p => p.id === me).at(-1))
    .toMatchObject({ z: 40, acousticZoneId: 'floor:40' });

  // Delete the elevator once its door shuts, so a later run can build on the same square.
  await expect.poll(() => car()?.live?.state, { timeout: 15_000 }).toBe('idle');
  await builder.keyboard.press('Shift+W');
  await pressUntil(builder, 'e', /^Elevators/);
  await builder.keyboard.press('Enter');
  await pressUntil(builder, 'ArrowDown', /^Elevator, 3 stops/);
  await builder.keyboard.press('Enter');
  await pressUntil(builder, 'd', /^Delete elevator/);
  await builder.keyboard.press('Enter');
  await builder.keyboard.press('ArrowDown');
  await expect(status(builder)).toHaveText('Yes');
  await builder.keyboard.press('Enter');
  await expect.poll(() => builderApp.received('elevator_remove').some(p => p.elevatorId === elevator.id)).toBe(true);
  expect(builderApp.errors).toEqual([]);
  expect(riderApp.errors).toEqual([]);
});
