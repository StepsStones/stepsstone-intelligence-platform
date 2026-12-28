import type { SearchLocationSummaryRead } from "../../types/searchIntelligence";

export interface KeywordClassificationSuggestion {
  locationId: number | null;
  locationName: string | null;
  category: string | null;
  intent: string | null;
  matchedFields: string[];
}

const CATEGORY_RULES: Array<{ category: string; patterns: RegExp[] }> = [
  {
    category: "Senior Living",
    patterns: [/\bsenior\b/i, /\bretirement\b/i, /\bassisted living\b/i, /\belder\b/i],
  },
  {
    category: "Commercial Properties",
    patterns: [/\bcommercial\b/i, /\boffice\b/i, /\bretail\b/i, /\bshop\b/i, /\bwarehouse\b/i, /\bindustrial\b/i],
  },
  {
    category: "Residential Plots",
    patterns: [/\bplot(s)?\b/i, /\bland\b/i, /\bdtcp\b/i, /\bcmda\b/i, /\blayout\b/i, /\bground\b/i],
  },
  {
    category: "Villas",
    patterns: [/\bvilla(s)?\b/i, /\bindependent house\b/i, /\brow house\b/i, /\bduplex\b/i, /\bhouse for sale\b/i],
  },
  {
    category: "Gated Communities",
    patterns: [/\bgated community\b/i, /\bgated\b/i],
  },
  {
    category: "Luxury Housing",
    patterns: [/\bluxury\b/i, /\bpremium\b/i, /\bpenthouse\b/i, /\bultra\b/i],
  },
  {
    category: "Affordable Housing",
    patterns: [/\baffordable\b/i, /\bbudget\b/i, /\blow cost\b/i],
  },
  {
    category: "Apartments & Flats",
    patterns: [/\bapartment(s)?\b/i, /\bflat(s)?\b/i, /\b\d\s*bhk\b/i, /\bcondo\b/i],
  },
  {
    category: "Property Investment",
    patterns: [/\binvest(ment|ing)?\b/i, /\broi\b/i, /\bappreciation\b/i, /\bbest area\b/i, /\bbest location\b/i],
  },
];

const INTENT_RULES: Array<{ intent: string; label: string; patterns: RegExp[] }> = [
  {
    intent: "price_research",
    label: "Price Research",
    patterns: [/\bprice(s)?\b/i, /\brate(s)?\b/i, /\bcost\b/i, /\bsq\s?ft\b/i, /\bsqft\b/i, /\bper square\b/i],
  },
  {
    intent: "property_approval_research",
    label: "Approval Research",
    patterns: [/\bdtcp\b/i, /\bcmda\b/i, /\brera\b/i, /\bapprov(ed|al)\b/i, /\bpatta\b/i],
  },
  {
    intent: "investment_research",
    label: "Investment Research",
    patterns: [/\binvest(ment|ing)?\b/i, /\broi\b/i, /\breturn(s)?\b/i, /\bappreciation\b/i],
  },
  {
    intent: "location_research",
    label: "Location Research",
    patterns: [/\bbest area\b/i, /\bbest location\b/i, /\bwhere to buy\b/i, /\bupcoming\b/i],
  },
  {
    intent: "purchase_intent",
    label: "Purchase Intent",
    patterns: [/\bfor sale\b/i, /\bbuy\b/i, /\bready to move\b/i, /\bnew launch\b/i, /\bprojects?\b/i],
  },
];

export const INTENT_OPTIONS: Array<{ value: string; label: string }> = [
  { value: "property_discovery", label: "Property Discovery" },
  { value: "purchase_intent", label: "Purchase Intent" },
  { value: "price_research", label: "Price Research" },
  { value: "property_approval_research", label: "Approval Research" },
  { value: "investment_research", label: "Investment Research" },
  { value: "location_research", label: "Location Research" },
];

/**
 * Deterministic keyword classifier using monitored PostgreSQL location names.
 * Zero AI calls. Keeps keyword location separate from Google Ads geo audience.
 */
export function classifyKeywordDeterministic(
  text: string,
  locations: SearchLocationSummaryRead[]
): KeywordClassificationSuggestion {
  const sample = text.trim();
  if (!sample) {
    return { locationId: null, locationName: null, category: null, intent: null, matchedFields: [] };
  }

  const matchedFields: string[] = [];
  let locationId: number | null = null;
  let locationName: string | null = null;

  // Match longest location name first so multi-word localities win
  const sortedLocs = locations
    .slice()
    .sort((a, b) => b.location_name.length - a.location_name.length);

  for (const loc of sortedLocs) {
    const escaped = loc.location_name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    const regex = new RegExp(`\\b${escaped}\\b`, "i");
    if (regex.test(sample)) {
      locationId = loc.location_id;
      locationName = loc.location_name;
      matchedFields.push("location");
      break;
    }
  }

  let category: string | null = null;
  for (const rule of CATEGORY_RULES) {
    if (rule.patterns.some((p) => p.test(sample))) {
      category = rule.category;
      matchedFields.push("category");
      break;
    }
  }

  let intent: string | null = null;
  for (const rule of INTENT_RULES) {
    if (rule.patterns.some((p) => p.test(sample))) {
      intent = rule.intent;
      matchedFields.push("intent");
      break;
    }
  }

  return { locationId, locationName, category, intent, matchedFields };
}
