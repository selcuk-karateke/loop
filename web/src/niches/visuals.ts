/**
 * Local niche card visuals — keyed by pipeline/niches.py NICHE_CATALOG ids.
 * Assets live under web/public/niches/ (served as /niches/<id>.svg).
 */

const NICHE_IDS = [
  "rain_fireplace",
  "cozy_jazz",
  "fantasy_worlds",
  "white_noise",
  "rain_sounds_generic",
  "relaxing_jazz",
  "spaceship_ambience",
  "medieval_tavern_ambience",
] as const;

export type NicheVisualId = (typeof NICHE_IDS)[number];

const VISUAL_BY_ID: Record<NicheVisualId, string> = {
  rain_fireplace: "/niches/rain_fireplace.svg",
  cozy_jazz: "/niches/cozy_jazz.svg",
  fantasy_worlds: "/niches/fantasy_worlds.svg",
  white_noise: "/niches/white_noise.svg",
  rain_sounds_generic: "/niches/rain_sounds_generic.svg",
  relaxing_jazz: "/niches/relaxing_jazz.svg",
  spaceship_ambience: "/niches/spaceship_ambience.svg",
  medieval_tavern_ambience: "/niches/medieval_tavern_ambience.svg",
};

export function nicheVisualSrc(nicheId: string): string | null {
  if (nicheId in VISUAL_BY_ID) {
    return VISUAL_BY_ID[nicheId as NicheVisualId];
  }
  return null;
}

export function knownNicheVisualIds(): readonly NicheVisualId[] {
  return NICHE_IDS;
}
