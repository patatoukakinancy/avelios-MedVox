import type { Epilogue } from '../protocol'

// Like the backend, the fake server leaves a voicemail only after a few turns.
export const EPILOGUE_MIN_TURNS = 3

// A placeholder with no clinical content and no audio: only the beep is heard.
export const MOCK_EPILOGUE: Epilogue = {
  type: 'epilogue',
  outcome: 'missed',
  text: '[mock voicemail] This is a placeholder message from your patient.',
  takeaway: '[mock] This is a placeholder explanation.',
  audio: null,
  audio_mime: 'audio/mpeg',
}
