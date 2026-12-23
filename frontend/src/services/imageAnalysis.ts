import { post } from './api'

export interface MedicalTermItem {
  term: string
  type?: string
}

export interface ImageAnalysisResult {
  extracted_text?: string
  analysis_result?: string
  analysis?: string
  medical_terms?: MedicalTermItem[] | Record<string, string[]> | string[]
  [key: string]: unknown
}

export const imageAnalysisApi = {
  /** 上传医疗图片并分析（对接后端 /api/v1/image/analyze） */
  analyze: (file: File) => {
    const formData = new FormData()
    formData.append('file', file)
    return post<ImageAnalysisResult>('/image/analyze', formData)
  },
}
