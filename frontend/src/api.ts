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
  status: string
  screenplay: Screenplay | null
  approved?: boolean | null
  character_bible?: CharacterBible | null
  characters_approved?: boolean | null
  character_error?: string | null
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
}

export interface CharacterBible {
  characters: CharacterProfile[]
}

async function request<T>(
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

export function startProduction(files: File[]) {
  const formData = new FormData()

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
  approved: boolean
) {
  return request<Production>(
    `/api/production/${encodeURIComponent(runId)}/review`,
    {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
      },
      body: JSON.stringify({ approved }),
    }
  )
}