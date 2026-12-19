import type { InfrastructureProjectListItem } from "../types/intelligence";

export interface DuplicateOverlapCluster {
  clusterKey: string;
  title: string;
  hasStatusConflict: boolean;
  distinctStatuses: string[];
  projects: Array<{
    id: number;
    project_name: string;
    category: string;
    status: string;
    verification_status: string;
    primary_location: string | null;
  }>;
  auditNote: string;
}

const STOP_WORDS = new Set([
  "chennai",
  "phase",
  "ii",
  "iii",
  "iv",
  "via",
  "and",
  "the",
  "for",
  "section",
  "sections",
  "corridor",
  "project",
  "proposed",
  "proposal",
  "study",
  "extension",
  "packages",
  "package",
  "road",
  "link",
  "between",
  "four",
  "laning",
  "including",
]);

function normalizeTokens(name: string): Set<string> {
  const cleaned = name
    .toLowerCase()
    .replace(/multi[\s-]*modal/g, "multimodal")
    .replace(/water[\s-]*metro/g, "watermetro")
    .replace(/[^a-z0-9\s]/g, " ")
    .split(/\s+/)
    .filter((w) => w.length > 2 && !STOP_WORDS.has(w));
  return new Set(cleaned);
}

function jaccardSimilarity(a: Set<string>, b: Set<string>): number {
  if (a.size === 0 || b.size === 0) return 0;
  let intersection = 0;
  for (const item of a) {
    if (b.has(item)) intersection += 1;
  }
  const union = a.size + b.size - intersection;
  return union > 0 ? intersection / union : 0;
}

/**
 * Inspect loaded infrastructure project records dynamically to surface potential
 * overlapping entries or conflicting lifecycle statuses without auto-merging records.
 */
export function detectPotentialDuplicateClusters(
  projects: InfrastructureProjectListItem[]
): DuplicateOverlapCluster[] {
  if (projects.length < 2) return [];

  const tokenized = projects.map((p) => ({
    project: p,
    tokens: normalizeTokens(p.project_name),
  }));

  const visited = new Set<number>();
  const clusters: DuplicateOverlapCluster[] = [];

  for (let i = 0; i < tokenized.length; i++) {
    const root = tokenized[i];
    if (visited.has(root.project.id)) continue;

    const members = [root.project];
    for (let j = i + 1; j < tokenized.length; j++) {
      const candidate = tokenized[j];
      if (visited.has(candidate.project.id)) continue;

      const sim = jaccardSimilarity(root.tokens, candidate.tokens);
      if (sim >= 0.48) {
        members.push(candidate.project);
      }
    }

    if (members.length >= 2) {
      for (const m of members) visited.add(m.id);
      const distinctStatuses = Array.from(new Set(members.map((m) => m.status))).sort();
      const hasStatusConflict = distinctStatuses.length > 1;

      clusters.push({
        clusterKey: members.map((m) => m.id).join("-"),
        title: members[0].project_name,
        hasStatusConflict,
        distinctStatuses,
        projects: members.map((m) => ({
          id: m.id,
          project_name: m.project_name,
          category: m.category,
          status: m.status,
          verification_status: m.verification_status,
          primary_location: m.primary_location,
        })),
        auditNote: hasStatusConflict
          ? `Conflicting statuses (${distinctStatuses.join(" vs ")}) across overlapping records — verify stretch/package scope and official evidence before merging.`
          : "Similar naming/stretch scope — confirm whether distinct sub-packages or duplicate discoveries before consolidation.",
      });
    }
  }

  return clusters.sort((a, b) => Number(b.hasStatusConflict) - Number(a.hasStatusConflict));
}
