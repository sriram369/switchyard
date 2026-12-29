/** Shapes shared by the build-time reader (home.ts) and the switch on the homepage. */

/** One recorded request: its whole time, and how much of that went into waiting for a frozen model. */
export type Ride = { totalMs: number; waitedMs: number };

export type SwitchTest = {
  healthy: Ride;
  first: Ride;
  later: Ride;
  recovered: Ride;
  secondsBetween: number;
  answered: number;
  /** How many of them asked the frozen model first and waited for it. */
  waited: number;
  asked: number;
  date: string;
  href: string;
};
