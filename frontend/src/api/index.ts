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
  generation?: GenerationReport | null
}

export type GenerationMode = 'preview' | 'full'

export type InferenceMethod = 'analytical' | 'learned' | 'component'
export type GlyphEvidenceStatus = 'unverified' | 'local_reference' | 'prior_compensation' | 'unavailable'

export interface ModelManifest {
  format?: string
  base_mode?: string
  reference_font_sha256?: string | null
  shared_checkpoint_sha256?: string | null
  component_dictionary_sha256?: string | null
  sample_sha256?: string | null
  config_sha256?: string | null
  sample_count?: number
  unique_samples?: number
  maximum_style_references?: number | null
}

export interface QualityAssessment {
  assessment_status?: 'not_assessed' | 'insufficient_data' | 'estimated'
  metric?: 'writer_held_out_shape_iou'
  shape_iou_mean?: number | null
  shape_iou_ci95?: number[] | null
  style_fidelity_score?: null
  style_fidelity_status?: 'not_calibrated'
  evidence_characters?: number
  support_characters?: number
  holdout_characters?: number
  initial_trial_point?: 64
  trial_point_status?: 'below' | 'at_or_above'
  model_weight_adaptation?: 'not_performed'
  note?: string | null
}

export interface InferenceCompensation {
  strategy?: 'reference_conditioned_shared_prior'
  below_initial_trial_point?: boolean
  low_sample_count_uses_prior?: boolean
  note?: string | null
}

export interface ComponentPosition {
  component: string
  role: string
}

export interface GlyphInference {
  method: InferenceMethod | null
  matched_components: Array<ComponentPosition & { evidence: number; reference_chars?: string[] }>
  layout_components?: number
  eligible_components?: number
  applied_components?: number
  fallback: 'none' | 'partial_reference' | 'no_reference' | 'shape_guard' | 'no_effect' | 'unsupported_template' | 'unexportable_outline' | 'empty_candidate'
  evidence_status?: GlyphEvidenceStatus
}

export interface InferenceSummary {
  profile_version: number
  component_enabled: boolean
  component_dictionary_sha256?: string | null
  deformation_strength: number
  component_strength: number
  methods?: Partial<Record<InferenceMethod, number>>
  sample_suggestions?: Array<{ char: string; components: ComponentPosition[] }>
  model_manifest?: ModelManifest | null
  quality_assessment?: QualityAssessment | null
  compensation?: InferenceCompensation | null
}

export interface GenerationGlyph {
  char: string
  source: 'original' | 'inferred' | 'missing'
  status: 'exported' | 'needs_review' | 'missing' | 'excluded'
  included: boolean
  inference?: GlyphInference | null
}

export interface GenerationReport {
  revision?: string
  method: 'analytical' | 'learned'
  target: 'preview' | 'gb2312' | 'custom'
  samples: number
  unique_samples: number
  target_count: number
  traced_count: number
  inferred_count: number
  review_count: number
  missing_count: number
  excluded_count?: number
  coverage_count: number
  style_score: number | null
  status: 'unverified'
  glyphs: GenerationGlyph[]
  inference?: InferenceSummary | null
  requested_chars: string
  elapsed_seconds: number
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

export interface AnnotationBox extends BBox {
  text: string
  confidence: number
}

export interface AnnotationsResponse {
  source_image: string
  boxes: AnnotationBox[]
  recognized_chars: number
}

export const getAnnotations = (projectId: string, sourceImage: string) =>
  api.get<AnnotationsResponse>(`/projects/${projectId}/annotations`, {
    params: { source_image: sourceImage },
  })

export const saveAnnotations = (projectId: string, sourceImage: string, boxes: AnnotationBox[]) =>
  api.put<AnnotationsResponse>(`/projects/${projectId}/annotations`, {
    source_image: sourceImage,
    boxes,
  })

export const recognizeBatch = (projectId: string, sourceImage: string, boxes: BBox[]) =>
  api.post<{ results: Array<{ char: string; confidence: number }> }>(
    `/projects/${projectId}/recognize-batch`,
    { source_image: sourceImage, boxes }
  )

export const detectText = (projectId: string, sourceImage: string, sensitivity: number = 5) =>
  api.post<{ boxes: Array<{ x: number; y: number; w: number; h: number; text: string; confidence: number }> }>(
    `/projects/${projectId}/detect-text?source_image=${encodeURIComponent(sourceImage)}&sensitivity=${sensitivity}`
  )

export type GridPoint = [number, number]
export type GridRuleColor = 'red' | 'green' | 'neutral'
export type GridRowLayout = 'continuous' | 'guttered'

export interface GridBox extends AnnotationBox {
  row: number
  column: number
}

export interface GridRecognition {
  rows: number
  columns: number
  boxes: GridBox[]
}

export const recognizeGrid = (
  projectId: string,
  sourceImage: string,
  ruleColor: GridRuleColor,
  rowLayout: GridRowLayout,
  corners: GridPoint[] | null,
  signal: AbortSignal,
) => api.post<GridRecognition>(`/projects/${projectId}/recognize-grid`, {
  source_image: sourceImage,
  rule_color: ruleColor,
  row_layout: rowLayout,
  corners,
}, { signal })

// Generation
export const generateFont = (
  projectId: string,
  mode: GenerationMode = 'preview',
  targetText?: string,
) =>
  api.post(`/projects/${projectId}/generate`, {
    mode,
    ...(targetText ? { target_text: targetText } : {}),
  })

// Download
const artifactQuery = (revision?: string) => revision ? `?revision=${encodeURIComponent(revision)}` : ''

export const saveReviewedFont = (projectId: string, revision: string, excludedChars: string) =>
  api.post<GenerationReport>(`/projects/${projectId}/review-export`, {
    revision,
    excluded_chars: excludedChars,
  })

export const getDownloadUrl = (projectId: string, revision?: string) =>
  `/api/projects/${projectId}/download${artifactQuery(revision)}`

export const getGenerationReportUrl = (projectId: string, revision?: string) =>
  `/api/projects/${projectId}/generation-report${artifactQuery(revision)}`

export const getStyleModelUrl = (projectId: string, revision?: string) =>
  `/api/projects/${projectId}/style-model${artifactQuery(revision)}`

export const getPreviewUrl = (projectId: string, text?: string) => {
  const params = text ? `?text=${encodeURIComponent(text)}` : ''
  return `/api/projects/${projectId}/preview${params}`
}

export default api
