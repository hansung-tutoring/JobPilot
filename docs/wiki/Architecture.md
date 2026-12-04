# 시스템 구조

Next.js와 TypeScript 프런트가 로컬 API 프록시를 거쳐 FastAPI에 요청합니다. PostgreSQL에는 공고, 보완 자료, 프로필 및 분석 스냅샷이 저장됩니다. 잡코리아 수집은 내부 Playwright/Chromium 작업자를 사용합니다. API가 수집, OCR 및 분석 큐를 처리하고, 실제 AI를 선택한 때만 Gemini에 구조화 요청을 보냅니다. 결과 조회는 저장된 결과를 읽습니다.
