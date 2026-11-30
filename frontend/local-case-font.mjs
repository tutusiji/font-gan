import { readFile } from 'node:fs/promises'

const pilotPath = '../backend/storage/handwriting-pilot/hanzigen/'
const personalPath = '../backend/storage/personal-style-evaluation-all/'
const learnedPhotoPath = '../backend/storage/casia-personal-v2-photo-pilot/writer-1/'
const v3ResearchPath = '../backend/storage/casia-personal-v3/'
const v4ResearchPath = '../backend/storage/casia-personal-v4/results/'
const caseAssets = new Map([
  ['/__case_assets/annotated.ttf', [pilotPath + 'annotated.ttf', 'font/ttf']],
  ['/__case_assets/unseen.ttf', [personalPath + 'unseen.ttf', 'font/ttf']],
  ['/__case_assets/unseen-report.json', [personalPath + 'report.json', 'application/json']],
  ['/__case_assets/unseen-comparison.png', [personalPath + 'comparison.png', 'image/png']],
  ['/__case_assets/learned-photo.ttf', [learnedPhotoPath + 'unseen.ttf', 'font/ttf']],
  ['/__case_assets/learned-photo-report.json', [learnedPhotoPath + 'report.json', 'application/json']],
  ['/__case_assets/learned-v3-photo.ttf', [v3ResearchPath + 'photo/writer-1/unseen.ttf', 'font/ttf']],
  ['/__case_assets/learned-v3-photo-report.json', [v3ResearchPath + 'photo/writer-1/report.json', 'application/json']],
  ['/__case_assets/learned-v3-test-summary.json', [v3ResearchPath + 'results-fast/paired-summary.json', 'application/json']],
  ['/__case_assets/learned-v4-components.ttf', [v4ResearchPath + 'writer-1/components.ttf', 'font/ttf']],
  ['/__case_assets/learned-v4-baseline.ttf', [v4ResearchPath + 'writer-1/baseline.ttf', 'font/ttf']],
  ['/__case_assets/learned-v4-summary.json', [v4ResearchPath + 'summary.json', 'application/json']],
  ['/__case_assets/learned-v4-comparison.png', [v4ResearchPath + 'writer-1/comparison.png', 'image/png']],
])
const loopbackAddresses = new Set(['127.0.0.1', '::1', '::ffff:127.0.0.1'])

async function serveFont(request, response, next) {
  const asset = caseAssets.get(request.url?.split('?')[0])
  if (!asset) {
    next()
    return
  }
  if (!loopbackAddresses.has(request.socket.remoteAddress ?? '')) {
    response.writeHead(404).end()
    return
  }
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    response.writeHead(405, { Allow: 'GET, HEAD' }).end()
    return
  }

  const [filename, contentType] = asset
  let content
  try {
    content = await readFile(new URL(filename, import.meta.url))
  } catch {
    response.writeHead(404).end()
    return
  }
  response.writeHead(200, {
    'Content-Type': contentType,
    'Content-Length': content.length,
    'Cache-Control': 'private, max-age=60',
  })
  response.end(request.method === 'HEAD' ? undefined : content)
}

// Keep the research sample available during local demos without bundling its bytes.
export function localCaseFont() {
  return {
    name: 'local-case-font',
    configureServer(server) { server.middlewares.use(serveFont) },
    configurePreviewServer(server) { server.middlewares.use(serveFont) },
  }
}
