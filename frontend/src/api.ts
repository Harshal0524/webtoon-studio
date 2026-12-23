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
  return request<{
    run_id: string
    status: string
    approved: boolean
  }>(`/api/production/${encodeURIComponent(runId)}/review`, {
    method: 'POST',
    headers: {
      'Content-Type': 'application/json',
    },
    body: JSON.stringify({ approved }),
  })
}