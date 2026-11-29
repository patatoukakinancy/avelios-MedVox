import type { Difficulty, Persona, Sex } from './caseTypes'

// Ready descriptions for the "Create a patient" screen. Choosing one only fills the form (no request, no cost).
// All six were generated once with the real backend and gave a valid case. Different diseases, ages and temperaments:
// two patients with the same disease should still feel different, so the style can be changed after choosing.
export interface Suggestion {
  title: string
  summary: string
  vignette: string
  age: number
  sex: Sex
  persona: Persona
  difficulty: Difficulty
}

export const SUGGESTIONS: Suggestion[] = [
  {
    title: 'Night cough in a nurse',
    summary: 'Asthma · anxious talker · medium',
    vignette:
      'A 34 year old nurse with asthma. Wheezy and coughing at night for three weeks, worse after cold air, and she keeps skipping her preventer inhaler because she hates the taste. Lives with her partner.',
    age: 34,
    sex: 'female',
    persona: 'anxious_talker',
    difficulty: 'medium',
  },
  {
    title: 'Tired and always cold',
    summary: 'Underactive thyroid · plays it down · hard',
    vignette:
      'A 62 year old retired teacher with an underactive thyroid that has not been picked up yet. Tired for months, always cold, constipated, weight up a few kilos. Her mother had thyroid problems. She plays it down.',
    age: 62,
    sex: 'female',
    persona: 'stoic_downplayer',
    difficulty: 'hard',
  },
  {
    title: 'Burning after meals',
    summary: 'Reflux or ulcer · plays it down · easy',
    vignette:
      'A 47 year old delivery driver with burning upper stomach pain after meals and at night for two months. Drinks beer most evenings, takes ibuprofen for his back, skips meals at work. Jokes about everything.',
    age: 47,
    sex: 'male',
    persona: 'stoic_downplayer',
    difficulty: 'easy',
  },
  {
    title: 'Headaches and a brain tumour fear',
    summary: 'Migraine · anxious talker · medium',
    vignette:
      'A 28 year old graphic designer with a throbbing one-sided headache with light sensitivity and nausea, about twice a month, worse around her period. Takes the combined pill. Anxious that it is a brain tumour.',
    age: 28,
    sex: 'female',
    persona: 'anxious_talker',
    difficulty: 'medium',
  },
  {
    title: 'Confused and passing urine often',
    summary: 'Urine infection in an older man · proud · hard',
    vignette:
      'A 78 year old retired bus driver brought by his daughter because he has been confused and passing urine more often with a burning feeling for three days. Has type 2 diabetes. Proud and does not want a fuss.',
    age: 78,
    sex: 'male',
    persona: 'stoic_downplayer',
    difficulty: 'hard',
  },
  {
    title: 'Low mood after a bereavement',
    summary: 'Depression · hides it · hard',
    vignette:
      'A 41 year old primary school teacher with low mood, poor sleep, no energy and no pleasure in anything for three months since her father died. Drinking more wine. Hides how bad it is.',
    age: 41,
    sex: 'female',
    persona: 'stoic_downplayer',
    difficulty: 'hard',
  },
]
