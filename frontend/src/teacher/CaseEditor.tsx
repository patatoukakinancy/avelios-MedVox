import { newCue, newExtraItem, newFact, setIn, textToLines, textToTerms } from './caseHelpers'
import {
  DISCLOSURES,
  FACT_CATEGORIES,
  PERSONAS,
  SECTIONS,
  VOICES,
  isLocked,
  type CaseData,
  type CaseFact,
} from './caseTypes'
import { ListInput, NumberInput, SelectInput, TextArea, TextInput } from './fields'

interface Props {
  data: CaseData
  onChange: (data: CaseData) => void
}

const toOptions = <T extends string>(values: readonly T[]) =>
  values.map((value) => ({ value, label: value.replaceAll('_', ' ') }))

const DIFFICULTIES = toOptions(['easy', 'medium', 'hard'])
const SEXES = toOptions(['female', 'male'])
const VOICE_OPTIONS = toOptions(VOICES)

// The form for the whole case. Every field the backend accepts can be changed here.
export function CaseEditor({ data, onChange }: Props) {
  const card = data.public_card
  const background = data.osce_behavior
  const facts = data.clinical_background.facts
  const set = (path: (string | number)[], value: unknown) => onChange(setIn(data, path, value))
  const factIds = facts.map((fact) => fact.id)
  const lockedIds = facts.filter(isLocked).map((fact) => fact.id)
  const cues = background.emotional_cues
  const extras = background.rubric_extra ?? []

  return (
    <div className="editor">
      <section className="editor-section">
        <h2>The patient</h2>
        <p className="muted">What the student sees on the patient card.</p>
        <div className="grid">
          <TextInput label="Name" value={card.display_name} onChange={(v) => set(['public_card', 'display_name'], v)} />
          <NumberInput label="Age" value={card.age} min={0} max={120} onChange={(v) => set(['public_card', 'age'], v)} />
          <SelectInput
            label="Sex"
            value={card.sex}
            options={SEXES}
            onChange={(v) => set(['public_card', 'sex'], v)}
          />
          <SelectInput
            label="Difficulty"
            value={card.difficulty}
            options={DIFFICULTIES}
            onChange={(v) => set(['public_card', 'difficulty'], v)}
          />
          <NumberInput
            label="Minutes"
            value={card.estimated_minutes}
            min={1}
            onChange={(v) => set(['public_card', 'estimated_minutes'], v)}
          />
          <TextInput label="Setting" value={card.setting} onChange={(v) => set(['public_card', 'setting'], v)} />
        </div>
        <TextInput
          label="What the patient says is wrong"
          hint="In the patient's own words. No diagnosis."
          value={card.presenting_complaint}
          onChange={(v) => set(['public_card', 'presenting_complaint'], v)}
        />
        <div className="grid">
          <TextInput
            label="Occupation"
            value={data.clinical_background.occupation}
            onChange={(v) => set(['clinical_background', 'occupation'], v)}
          />
          <TextInput
            label="Life and home"
            value={data.clinical_background.social_context}
            onChange={(v) => set(['clinical_background', 'social_context'], v)}
          />
        </div>
      </section>

      <section className="editor-section">
        <h2>Personality and voice</h2>
        <div className="grid">
          <SelectInput
            label="Style"
            value={background.persona ?? 'generic'}
            options={PERSONAS}
            hint="How the patient reacts when the student is kind, blunt or interrupts."
            onChange={(v) => set(['osce_behavior', 'persona'], v)}
          />
          <SelectInput
            label="Voice"
            value={background.voice.voice_id}
            options={
              VOICES.includes(background.voice.voice_id)
                ? VOICE_OPTIONS
                : [...VOICE_OPTIONS, { value: background.voice.voice_id, label: `${background.voice.voice_id} (not a known voice)` }]
            }
            onChange={(v) => set(['osce_behavior', 'voice', 'voice_id'], v)}
          />
        </div>
        <TextArea
          label="How the voice sounds"
          rows={2}
          value={background.voice.tone_instructions}
          onChange={(v) => set(['osce_behavior', 'voice', 'tone_instructions'], v)}
        />
        <TextArea
          label="Personality"
          rows={2}
          value={background.personality}
          onChange={(v) => set(['osce_behavior', 'personality'], v)}
        />
        <TextArea
          label="Way of speaking"
          rows={2}
          value={background.speaking_style}
          onChange={(v) => set(['osce_behavior', 'speaking_style'], v)}
        />
        <TextArea
          label="Feeling at the start"
          rows={2}
          value={background.emotional_state}
          onChange={(v) => set(['osce_behavior', 'emotional_state'], v)}
        />
        <TextArea
          label="First thing the patient says"
          rows={2}
          hint="The idea, not a script: the patient says it in new words each time. Keep it vague and short."
          value={background.opening_line}
          onChange={(v) => set(['osce_behavior', 'opening_line'], v)}
        />
        <div className="grid three">
          <TextArea
            label="What they think it is"
            rows={2}
            value={background.ideas_concerns_expectations.ideas}
            onChange={(v) => set(['osce_behavior', 'ideas_concerns_expectations', 'ideas'], v)}
          />
          <TextArea
            label="What worries them"
            rows={2}
            value={background.ideas_concerns_expectations.concerns}
            onChange={(v) => set(['osce_behavior', 'ideas_concerns_expectations', 'concerns'], v)}
          />
          <TextArea
            label="What they hope for"
            rows={2}
            value={background.ideas_concerns_expectations.expectations}
            onChange={(v) => set(['osce_behavior', 'ideas_concerns_expectations', 'expectations'], v)}
          />
        </div>
        <TextInput
          label="A question they ask the doctor"
          value={background.question_for_doctor}
          onChange={(v) => set(['osce_behavior', 'question_for_doctor'], v)}
        />
        <TextInput
          label="How they react to the plan"
          value={background.reaction_to_plan}
          onChange={(v) => set(['osce_behavior', 'reaction_to_plan'], v)}
        />
        <TextInput
          label="When asked something they cannot know"
          value={background.unknown_question_response}
          onChange={(v) => set(['osce_behavior', 'unknown_question_response'], v)}
        />
      </section>

      <section className="editor-section">
        <h2>The story (facts)</h2>
        <p className="muted">
          The patient only says what is written here. A locked fact stays hidden until the student asks the specific
          question.
        </p>
        <ul className="fact-list">
          {facts.map((fact, index) => (
            <FactEditor
              key={index}
              fact={fact}
              onChange={(next) => set(['clinical_background', 'facts', index], next)}
              onRemove={() =>
                set(
                  ['clinical_background', 'facts'],
                  facts.filter((_, i) => i !== index),
                )
              }
            />
          ))}
        </ul>
        <button
          type="button"
          className="secondary"
          onClick={() => set(['clinical_background', 'facts'], [...facts, newFact(factIds)])}
        >
          Add a fact
        </button>
      </section>

      <section className="editor-section">
        <h2>Emotional moments</h2>
        <p className="muted">When the student touches a sensitive topic, the patient reacts and may reveal a locked fact.</p>
        <ul className="fact-list">
          {cues.map((cue, index) => (
            <li key={index} className="editor-item">
              <TextInput
                label="When the student…"
                value={cue.trigger}
                onChange={(v) => set(['osce_behavior', 'emotional_cues', index, 'trigger'], v)}
              />
              <TextInput
                label="The patient…"
                value={cue.reaction}
                onChange={(v) => set(['osce_behavior', 'emotional_cues', index, 'reaction'], v)}
              />
              {lockedIds.length > 0 && (
                <fieldset className="checks">
                  <legend>Facts this can reveal</legend>
                  {lockedIds.map((id) => (
                    <label key={id}>
                      <input
                        type="checkbox"
                        checked={cue.reveals_fact_ids.includes(id)}
                        onChange={(e) =>
                          set(
                            ['osce_behavior', 'emotional_cues', index, 'reveals_fact_ids'],
                            e.target.checked
                              ? [...cue.reveals_fact_ids, id]
                              : cue.reveals_fact_ids.filter((x) => x !== id),
                          )
                        }
                      />
                      {id}
                    </label>
                  ))}
                </fieldset>
              )}
              <button
                type="button"
                className="secondary"
                onClick={() =>
                  set(
                    ['osce_behavior', 'emotional_cues'],
                    cues.filter((_, i) => i !== index),
                  )
                }
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
        <button
          type="button"
          className="secondary"
          onClick={() => set(['osce_behavior', 'emotional_cues'], [...cues, newCue()])}
        >
          Add a moment
        </button>
      </section>

      <section className="editor-section">
        <h2>Words the patient never says</h2>
        <ListInput
          label="Medical words (one per line or comma-separated)"
          hint="The diagnosis and clinical terms. Everyday words like tired or cough are fine to say."
          value={background.avoid_terms ?? []}
          parse={textToTerms}
          onChange={(v) => set(['osce_behavior', 'avoid_terms'], v)}
        />
      </section>

      <section className="editor-section">
        <h2>Feedback checklist for this disease</h2>
        <p className="muted">
          Added to the general checklist after the consultation. Describe the question to ask, never the patient's
          answer.
        </p>
        <ul className="fact-list">
          {extras.map((item, index) => (
            <li key={index} className="editor-item">
              <TextInput
                label="Label"
                value={item.label}
                hint="For example: Asked whether it is worse at night"
                onChange={(v) => set(['osce_behavior', 'rubric_extra', index, 'label'], v)}
              />
              <div className="grid">
                <SelectInput
                  label="Section"
                  value={item.section}
                  options={toOptions(SECTIONS)}
                  onChange={(v) => set(['osce_behavior', 'rubric_extra', index, 'section'], v)}
                />
                <TextInput
                  label="Id"
                  value={item.id}
                  hint="Lowercase letters, digits and underscores"
                  onChange={(v) => set(['osce_behavior', 'rubric_extra', index, 'id'], v)}
                />
              </div>
              <TextInput
                label="What counts as asking it (for the grader)"
                value={item.hint ?? ''}
                onChange={(v) => set(['osce_behavior', 'rubric_extra', index, 'hint'], v)}
              />
              <label className="check-line">
                <input
                  type="checkbox"
                  checked={item.critical}
                  onChange={(e) => set(['osce_behavior', 'rubric_extra', index, 'critical'], e.target.checked)}
                />
                A must-ask question (a missed one is shown as critical)
              </label>
              <button
                type="button"
                className="secondary"
                onClick={() =>
                  set(
                    ['osce_behavior', 'rubric_extra'],
                    extras.filter((_, i) => i !== index),
                  )
                }
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
        <button
          type="button"
          className="secondary"
          onClick={() => set(['osce_behavior', 'rubric_extra'], [...extras, newExtraItem(extras.map((e) => e.id))])}
        >
          Add a checklist item
        </button>
      </section>
    </div>
  )
}

interface FactProps {
  fact: CaseFact
  onChange: (fact: CaseFact) => void
  onRemove: () => void
}

function FactEditor({ fact, onChange, onRemove }: FactProps) {
  const locked = isLocked(fact)
  const followUp = fact.disclosure === 'specific_follow_up'
  const update = (changes: Partial<CaseFact>) => onChange({ ...fact, ...changes })
  return (
    <li>
      <details className="editor-item">
        <summary>
          <strong>{fact.id || '(no id)'}</strong>
          <span className="muted"> · {fact.category.replaceAll('_', ' ')}</span>
          {locked && <span className="badge locked">locked</span>}
        </summary>
        <div className="grid">
          <TextInput
            label="Id"
            hint="Lowercase letters, digits and underscores"
            value={fact.id}
            onChange={(v) => update({ id: v })}
          />
          <SelectInput
            label="Topic"
            value={fact.category}
            options={toOptions(FACT_CATEGORIES)}
            onChange={(v) => update({ category: v })}
          />
        </div>
        <SelectInput
          label="When the patient says it"
          value={fact.disclosure}
          options={DISCLOSURES}
          onChange={(v) => update({ disclosure: v })}
        />
        <TextArea
          label="The truth (clinical wording, hidden from the student)"
          rows={2}
          value={fact.truth}
          onChange={(v) => update({ truth: v })}
        />
        <TextArea
          label="What the patient says"
          rows={2}
          hint="Everyday words, at most 2 short sentences."
          value={fact.patient_says}
          onChange={(v) => update({ patient_says: v })}
        />
        {followUp && (
          <>
            <TextInput
              label="What the patient says to a broad question first"
              hint="Vague but true, and it must not give the fact away."
              value={fact.first_answer ?? ''}
              onChange={(v) => update({ first_answer: v })}
            />
            <TextInput
              label="What the student has to ask"
              hint="For example: asks how many cigarettes a day"
              value={fact.reveal_when ?? ''}
              onChange={(v) => update({ reveal_when: v })}
            />
          </>
        )}
        {locked && (
          <ListInput
            label="Words in the student's question that unlock it (one per line)"
            hint="Regular expressions, not case sensitive. For example: smok|cigarette"
            value={fact.reveal_patterns ?? []}
            parse={textToLines}
            onChange={(v) => update({ reveal_patterns: v })}
          />
        )}
        <button type="button" className="secondary" onClick={onRemove}>
          Remove this fact
        </button>
      </details>
    </li>
  )
}
