import { parseReading } from './evidenceMarkdown'

self.onmessage = ({ data }) => {
  try {
    self.postMessage(parseReading(data))
  } catch (error) {
    self.postMessage({ error: error.message })
  }
}
