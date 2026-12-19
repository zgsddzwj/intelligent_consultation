import { post } from './api'

export interface ImageAnalysisResult {
  analysis?: string
  medical_terms?: Record<string, string[]> | string[]
  [key: string]: unknown
}

export const imageAnalysisApi = {
  analyze: (file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return post<ImageAnalysisResult>('/image_analysis/analyze', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    })
  },
}
