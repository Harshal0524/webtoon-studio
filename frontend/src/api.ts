export interface Dialogue {
  speaker: string
  line: string
}

export interface Scene {
  scene_number: number
  source_panels: number[]
  location: string
  characters: string[]
  action: string
  dialogue: Dialogue[]
  camera_direction: string
  estimated_duration: number
}

export interface Screenplay {
  title: string
  summary: string
  characters: string[]
  scenes: Scene[]
}

export interface Production {
  run_id: string
  series?: string
  status: string
  screenplay: Screenplay | null
  approved?: boolean | null
  character_bible?: CharacterBible | null
  characters_approved?: boolean | null
  character_error?: string | null
  art_approved?: boolean | null
  art_error?: string | null
  asset_warning?: string | null
  storyboard?: Storyboard | null
  storyboard_approved?: boolean | null
  storyboard_error?: string | null
  keyframes_approved?: boolean | null
  keyframe_error?: string | null
}

export interface CharacterProfile {
  character_id: string
  name: string
  aliases: string[]
  hair: string
  eyes: string
  body_type: string
  clothing: string
  distinguishing_features: string[]
  visual_description: string
  source_panels: number[]
  uncertainties: string[]
  portrait_url?: string
  image_prompt?: string
  design_id?: string
  art_reused?: boolean
  references?: { view: string; url: string }[]
}

export interface CharacterBible {
  characters: CharacterProfile[]
}

export interface StoryboardShot {
  shot_id: string
  scene_number: number
  shot_type: string
  character_ids: string[]
  duration_seconds: number
  source_panels: number[]
  action: string
  camera_movement: string
  dialogue: Dialogue[]
  keyframe_prompt: string
  motion_prompt: string
  reference_images: string[]
  keyframe_url?: string
  reference_kind?: "panel" | "character" | "text"
  reference_panel?: number | null
  reference_character?: string | null
  identity_conditioned?: boolean
}

export interface Storyboard {
  shots: StoryboardShot[]
  total_shots: number
  total_duration: number
}

export async function request<T>(
  url: string,
  options?: RequestInit
): Promise<T> {
  const response = await fetch(url, options)

  if (!response.ok) {
    const error = await response.json().catch(() => ({}))

    throw new Error(
      typeof error.detail === 'string'
        ? error.detail
        : `Request failed: ${response.status}`
    )
  }

  return response.json()
}

export function startProduction(files: File[], series = "") {
  const formData = new FormData()
  formData.append('series', series.trim())

  files.forEach(file => {
    formData.append('files', file)
  })

  return request<Production>('/api/production/start', {
    method: 'POST',
    body: formData,
  })
}

export function getProduction(runId: string) {
  return request<Production>(
    `/api/production/${encodeURIComponent(runId)}`
  )
}

export function reviewProduction(
  runId: string,
  approved: boolean,
  reuseDesigns: Record<string, string> = {}
) {
  return request<Production>(
    `/api/production/${encodeURIComponent(runId)}/review`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ approved, reuse_designs: reuseDesigns }),
    }
  )
}
export interface AnimationStatus {
  ffmpeg_available: boolean
  video_workflow: { configured: boolean; message: string }
  preview_url: string | null
  preview: { duration_seconds: number; generated_shots: number; shots: { shot_id: string; mode: string; duration_seconds: number; source_duration: number | null }[] } | null
  motion_urls: Record<string, string>
}

export function getAnimation(runId: string) {
  return request<AnimationStatus>(`/api/production/${encodeURIComponent(runId)}/animation`)
}

export function buildPreview(runId: string, useMotion: boolean) {
  return request<AnimationStatus>(`/api/production/${encodeURIComponent(runId)}/animation/preview`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ use_motion: useMotion }),
  })
}

export function generateMotion(runId: string, shotId: string, regenerate = false) {
  return request<AnimationStatus>(`/api/production/${encodeURIComponent(runId)}/shots/${encodeURIComponent(shotId)}/motion`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ regenerate }),
  })
}

export function replaceReference(runId: string, characterId: string, view: string, file: File) {
  const body = new FormData(); body.append('file', file)
  return request<{ replaced: string }>(`/api/production/${encodeURIComponent(runId)}/characters/${encodeURIComponent(characterId)}/references/${encodeURIComponent(view)}`, { method: 'POST', body })
}

export function replaceKeyframe(runId: string, shotId: string, file: File) {
  const body = new FormData(); body.append('file', file)
  return request<{ replaced: string }>(`/api/production/${encodeURIComponent(runId)}/shots/${encodeURIComponent(shotId)}/keyframe`, { method: 'POST', body })
}

export interface ApprovedDesign {
  design_id: string
  appearance: { hair: string; eyes: string; body_type: string; clothing: string; visual_description: string; distinguishing_features: string[] }
  front_url: string
}

export function getApprovedDesigns(runId: string) {
  return request<Record<string, ApprovedDesign[]>>(`/api/production/${encodeURIComponent(runId)}/character-library`)
}

export interface VisualEngineStatus {
  connected: boolean
  image: { profile: string; checkpoint: string; reference: string; ready: boolean; issues: string[] }
  video: { configured: boolean; ready: boolean; message: string; issues: string[] }
}

export function getVisualEngines() {
  return request<VisualEngineStatus>('/api/comfyui/engines')
}

export interface VoiceAssignment {
  speaker: string
  voice: string
  speed: number
}
export interface DialogueLine extends VoiceAssignment {
  line_id: string
  shot_id: string
  text: string
  start_seconds: number
  shot_start_seconds: number
  end_seconds: number
  duration_seconds: number
  audio_url: string
}
export interface DialogueStatus {
  voice: { configured: boolean; message: string }
  mouth_cues: { configured: boolean; message: string }
  ffmpeg_available: boolean
  cast: VoiceAssignment[]
  voices: { id: string; label: string }[]
  line_count: number
  timeline: {
    revision: string
    duration_seconds: number
    original_seconds: number
    extended_shots: number
    shots: { shot_id: string; original_seconds: number; duration_seconds: number; start_seconds: number }[]
    lines: DialogueLine[]
  } | null
  audio_url: string | null
  subtitles_url: string | null
  cues_url: string | null
  dubbed_url: string | null
}
function dialoguePath(runId: string) {
  return `/api/production/${encodeURIComponent(runId)}/dialogue`
}
export function getDialogue(runId: string) {
  return request<DialogueStatus>(dialoguePath(runId))
}
export function saveVoiceCast(runId: string, cast: VoiceAssignment[], rememberSeries: boolean) {
  return request<DialogueStatus>(`${dialoguePath(runId)}/cast`, {
    method: 'PUT', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ cast, remember_series: rememberSeries }),
  })
}
export function generateDialogue(runId: string, regenerate: boolean) {
  return request<DialogueStatus>(`${dialoguePath(runId)}/generate`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ regenerate }),
  })
}
export function generateMouthCues(runId: string) {
  return request<DialogueStatus>(`${dialoguePath(runId)}/mouth-cues`, { method: 'POST' })
}
export function buildDubbedPreview(runId: string, useMotion: boolean) {
  return request<DialogueStatus>(`${dialoguePath(runId)}/dubbed`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ use_motion: useMotion }),
  })
}

export interface MouthRect { x: number; y: number; width: number; height: number }
export interface MouthPlacement {
  id: string; shot_id: string; speaker: string; rect: MouthRect | null; atlas_url: string | null
}
export interface SoundAsset { id: string; name: string; kind: 'music' | 'sfx'; duration_seconds: number; url: string }
export interface SoundTrack { asset_id: string; start_seconds: number; shot_id: string | null; gain: number; loop: boolean }
export interface FinishOptions {
  use_motion: boolean; generate_missing_motion: boolean; include_dialogue: boolean; generate_missing_dialogue: boolean
  lip_sync: 'off' | 'sprites' | 'musetalk'; lip_shots: string[]
  interpolation: 'off' | 'rife' | 'duplicate'; upscale: 'off' | 'realesrgan'
  resolution: 'preview' | '1080p'; voice_gain: number; tracks: SoundTrack[]
}
interface EngineAvailability { configured: boolean; message: string }
export interface FinishStatus {
  rife: EngineAvailability; realesrgan: EngineAvailability; musetalk: EngineAvailability
  ffmpeg_available: boolean; voice_tools: { voice: EngineAvailability; mouth_cues: EngineAvailability }
  dialogue_ready: boolean; cues_ready: boolean; dialogue_lines: number; motion_engine: EngineAvailability; motion_shots: number; shot_count: number
  placements: MouthPlacement[]; audio: SoundAsset[]
  job: { id: string; state: string; message: string; completed: number; total: number; updated_at: string } | null
  latest: { revision: string; created_at: string; duration_seconds: number; width: number; height: number; fps: number;
    dialogue_revision: string | null; lip_synced_shots: number; speaking_shots: number; options: FinishOptions;
    shots: { shot_id: string; mode: string; duration_seconds: number; original_seconds: number; start_seconds: number }[];
    video_url: string; audio_url: string; subtitles_url: string | null; report_url: string } | null
}
function finishPath(runId: string) { return `/api/production/${encodeURIComponent(runId)}/finish` }
export function getFinish(runId: string) { return request<FinishStatus>(finishPath(runId)) }
export function renderFinal(runId: string, options: FinishOptions) {
  return request<FinishStatus>(`${finishPath(runId)}/render`, { method: 'POST',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(options) })
}
export function saveMouth(runId: string, id: string, rect: MouthRect, file?: File) {
  const body = new FormData()
  Object.entries(rect).forEach(([key, value]) => body.append(key, String(value)))
  if (file) body.append('file', file)
  return request<FinishStatus>(`${finishPath(runId)}/mouths/${encodeURIComponent(id)}`, { method: 'PUT', body })
}
export function removeMouth(runId: string, id: string) {
  return request<FinishStatus>(`${finishPath(runId)}/mouths/${encodeURIComponent(id)}`, { method: 'DELETE' })
}
export function uploadSound(runId: string, file: File, kind: 'music' | 'sfx') {
  const body = new FormData(); body.append('file', file); body.append('kind', kind)
  return request<FinishStatus>(`${finishPath(runId)}/audio`, { method: 'POST', body })
}
export function removeSound(runId: string, id: string) {
  return request<FinishStatus>(`${finishPath(runId)}/audio/${encodeURIComponent(id)}`, { method: 'DELETE' })
}
