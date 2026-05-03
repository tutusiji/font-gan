import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  timeout: 300000, // 5 min for long operations
})

export interface Project {
  id: string
  name: string
  status: string
  progress: number
  message: string
  uploaded_images: number
  uploaded_filenames: string[]
  recognized_chars: number
  generated_chars: number
  font_ready: boolean
}

export interface UploadResult {
  filename: string
  characters_found: number
  unique_characters: number
  characters: Array<{ char: string; confidence: number }>
}

export interface CharacterInfo {
  char: string
  unicode: string
  confidence: number
  source: string
  bbox?: [number, number, number, number]
}

// Projects
export const createProject = (name: string) =>
  api.post<Project>('/projects', { name })

export const getProject = (id: string) =>
  api.get<Project>(`/projects/${id}`)

export const deleteProject = (id: string) =>
  api.delete(`/projects/${id}`)

// Upload
export const uploadImages = (projectId: string, files: File[], skipOcr: boolean = false) => {
  const formData = new FormData()
  files.forEach(file => formData.append('files', file))
  const params = skipOcr ? '?skip_ocr=true' : ''
  return api.post<UploadResult[]>(`/projects/${projectId}/upload${params}`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
}

// Characters
export const getCharacters = (projectId: string) =>
  api.get<{ total: number; characters: CharacterInfo[] }>(`/projects/${projectId}/characters`)

export const updateCharacter = (projectId: string, char: string, correctedChar: string) =>
  api.put(`/projects/${projectId}/characters`, { char, corrected_char: correctedChar })

export const getCharacterImageUrl = (projectId: string, char: string) =>
  `/api/projects/${projectId}/characters/${encodeURIComponent(char)}/image`

// Source image & batch recognition
export const getSourceImageUrl = (projectId: string, filename: string) =>
  `/api/projects/${projectId}/source-image?filename=${encodeURIComponent(filename)}`

export interface BBox {
  x: number
  y: number
  w: number
  h: number
}

export const recognizeBatch = (projectId: string, sourceImage: string, boxes: BBox[]) =>
  api.post<{ results: Array<{ char: string; confidence: number }> }>(
    `/projects/${projectId}/recognize-batch`,
    { source_image: sourceImage, boxes }
  )

export const detectText = (projectId: string, sourceImage: string, sensitivity: number = 5) =>
  api.post<{ boxes: Array<{ x: number; y: number; w: number; h: number; text: string; confidence: number }> }>(
    `/projects/${projectId}/detect-text?source_image=${encodeURIComponent(sourceImage)}&sensitivity=${sensitivity}`
  )

// Generation
export const generateFont = (
  projectId: string,
  mode: string = 'preview',
  vqvaeEpochs: number = 100,
  ldmEpochs: number = 250,
  batchSize: number = 8,
  referenceFontPath?: string
) =>
  api.post(`/projects/${projectId}/generate`, {
    mode,
    vqvae_epochs: vqvaeEpochs,
    ldm_epochs: ldmEpochs,
    batch_size: batchSize,
    reference_font_path: referenceFontPath,
  })

// Download
export const getDownloadUrl = (projectId: string) =>
  `/api/projects/${projectId}/download`

export const getPreviewUrl = (projectId: string, text?: string) => {
  const params = text ? `?text=${encodeURIComponent(text)}` : ''
  return `/api/projects/${projectId}/preview${params}`
}

export default api
