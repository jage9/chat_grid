import { expect, test } from '@playwright/test';
import { login, pressUntil, register, status, step, watch } from './grid';

type Stop = { id: string; z: number };
type Elevator = { id: string; stops: Stop[]; live?: { state: string; controls?: { options: { id: string; label: string }[] } } };

test('a builder creates an elevator and a rider calls it, boards, chooses a stop and steps out', async ({ browser }) => {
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
  await pressUntil(builder, 's', /^Stops/);
  await builder.keyboard.press('Enter');
  // Stops in travel order as x, y, z; this car climbs the builder's square.
  await builder.keyboard.type('0, 1, 0; 0, 1, 40; 0, 1, 80');
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toContainText('0, 1, 0; 0, 1, 40; 0, 1, 80');
  await pressUntil(builder, 'c', /^Create elevator/);
  await builder.keyboard.press('Enter');
  await expect.poll(() => builderApp.received('elevator_upsert').length).toBeGreaterThan(0);
  const elevator = builderApp.received('elevator_upsert').at(-1)!.elevator as Elevator;
  expect(elevator.stops.map(stop => stop.z)).toEqual([0, 40, 80]);
  for (let i = 0; i < 3; i++) await builder.keyboard.press('Escape');
  await step(builder, builderApp, 'ArrowDown');

  await register(rider, 'rider');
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
  await pressUntil(rider, 'ArrowDown', new RegExp(label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')));
  await rider.keyboard.press('Enter');
  expect(riderApp.sent('elevator_select_stop').at(-1)).toMatchObject({ elevatorId: elevator.id, stopId: second.id });

  // The car travels and opens on the chosen stop; Use steps out onto its floor.
  await expect.poll(() => riderApp.received('elevator_status').at(-1)?.event, { timeout: 30_000 }).toBe('arrived');
  await expect.poll(() => car()?.live?.state, { timeout: 15_000 }).toBe('door_open');
  await rider.keyboard.press('Enter');
  await expect.poll(() => riderApp.received('update_position').filter(p => p.id === me).at(-1))
    .toMatchObject({ z: 40, acousticZoneId: 'floor:40' });
  expect(builderApp.errors).toEqual([]);
  expect(riderApp.errors).toEqual([]);
});
