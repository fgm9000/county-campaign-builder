/**
 * Checks the page runs across counties. Copy is written one county at a time, so only the page,
 * which holds several packages, can see a headline repeated between them.
 */

/** Compare headlines ignoring case, punctuation and spacing (same rule as copy_checks.py). */
export function headlineKey(text) {
  return (String(text).toLowerCase().match(/[a-z0-9]+/g) || []).join(" ");
}

/** Angle headlines that appear in more than one county. */
export function repeatedHeadlines(packages) {
  const seen = new Map();
  for (const pack of packages) {
    for (const angle of pack.angles) {
      for (const headline of angle.ads.headlines) {
        const key = headlineKey(headline.text);
        if (!seen.has(key)) seen.set(key, { text: headline.text, counties: new Set() });
        seen.get(key).counties.add(pack.county_name);
      }
    }
  }
  return [...seen.values()]
    .filter((entry) => entry.counties.size > 1)
    .map((entry) => ({ text: entry.text, counties: [...entry.counties].sort() }));
}
