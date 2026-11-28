/**
 * Break-even landing-page CVR: the conversion rate at which cost per lead equals the bid (CPC / bid).
 *
 * Display only. CPL and the traffic light are computed server-side and do not depend on this.
 */

function formatUsdShort(value) {
  return Number.isInteger(value) ? `$${value}` : `$${value.toFixed(2)}`;
}

function formatPct(ratio) {
  return `${(ratio * 100).toFixed(1)}%`;
}

/** Return the formatted values for the break-even line, or null when it cannot be computed. */
export function breakEvenCvrValues(bidUsd, cpcRange) {
  if (!Number.isFinite(bidUsd) || bidUsd <= 0) return null;
  const { min, max } = cpcRange || {};
  if (!Number.isFinite(min) || !Number.isFinite(max)) return null;
  return {
    cvrMin: formatPct(min / bidUsd),
    cvrMax: formatPct(max / bidUsd),
    bid: formatUsdShort(bidUsd),
    cpcMin: formatUsdShort(min),
    cpcMax: formatUsdShort(max),
  };
}

const ESTIMATE_KEYS = { green: "estimateGreen", yellow: "estimateYellow", red: "estimateRed" };

/**
 * Sentence key and values for a single CVR estimate. The verdict and the highest covered CPC come
 * from the server, so the sentence cannot disagree with the traffic light.
 */
export function profitableRange(econ, cpcRange, cvrRange) {
  const key = ESTIMATE_KEYS[econ?.verdict];
  const maxCpc = econ?.max_cpc_usd;
  const { min, max } = cpcRange || {};
  const cvr = cvrRange?.min;
  if (!key || !Number.isFinite(maxCpc) || maxCpc <= 0) return null;
  if (!Number.isFinite(min) || !Number.isFinite(max)) return null;
  if (!Number.isFinite(cvr) || cvr !== cvrRange.max) return null;
  return {
    key,
    values: {
      cvr: formatPct(cvr),
      cpcMin: formatUsdShort(min),
      cpcMax: formatUsdShort(max),
      maxCpc: formatUsdShort(maxCpc),
    },
  };
}
