/* Color follows the team, never its rank: you are slot 1, rivals take slots 2.. in roster-id
   order, so a team keeps its color across refreshes and filters. */
const SLOTS = ['var(--series-1)', 'var(--series-2)', 'var(--series-3)', 'var(--series-4)', 'var(--series-5)'];

export function teamColors(me, rivals) {
  const map = { [me]: SLOTS[0] };
  [...rivals]
    .sort((a, b) => a - b)
    .forEach((rid, i) => {
      map[rid] = SLOTS[i + 1] || 'var(--text-muted)';
    });
  return map;
}
