# JobPilot AI

채용공고와 내 경험을 근거로 대조해, 지원 전에 확인할 조건과 준비할 일을 정리하는 로컬 개인용 MVP입니다. 합격 확률을 예측하지 않습니다.

**프로필 입력 → 공고 선택 또는 URL 입력 → 필요 시 PDF·이미지·텍스트 보완 → 개인화 분석 → 근거·준비 전략 확인**

| 대표 화면 | 하는 일 |
| --- | --- |
| 채용공고 | 플랫폼, 지역, 직무로 검색하고 저장한 상세 자료를 확인합니다. |
| 프로필 | 학력·경력·프로젝트와 수행 근거를 관리합니다. |
| 자료 보완 | 빈 분석을 만들지 않고 자료를 저장·추출한 뒤 직군을 선택합니다. |
| 분석 결과 | 필수·우대조건, 경험 연결과 원문 근거를 확인합니다. 실제 AI는 지원 준비 질문도 제공할 수 있습니다. |

![가상 프로필과 예시 공고의 로컬 규칙 분석 결과](docs/demo/overview.png)

가상 프로필로 만든 예시 화면이며 실제 Gemini 응답이 아닙니다.

## 빠른 실행

Docker Compose가 필요합니다. `.env.example`을 `.env`로 복사하고 `POSTGRES_PASSWORD`에 새 로컬 DB용 비밀번호를 설정하세요.

```sh
cp .env.example .env
docker compose up -d --build --wait
```

[로컬 앱](http://127.0.0.1:3030)을 엽니다. 기본 포트는 `WEB_PORT`로 바꿀 수 있습니다. 키 없이 로컬 규칙 분석이 가능하며 초기 DB에 실제 프로필을 넣지 않습니다. 예시 항목은 직접 선택하고 저장할 때만 반영됩니다.

## 분석 모드

- **로컬 규칙:** 외부 전송 없이 제한된 비교 규칙을 실행합니다.
- **실제 AI:** `GEMINI_API_KEY`를 API에만 전달합니다. 키의 프로젝트가 결제 미연결 무료 구간임을 확인한 후에만 `GEMINI_FREE_TIER_CONFIRMED=true`로 설정하세요. 변경 후 `docker compose up -d --no-deps --force-recreate api`를 실행합니다. 미설정 시 앱에서 설정 필요 상태를 표시합니다.
- **모의 테스트:** 외부 응답을 대체하는 테스트 전용 경로이며 실제 모델 성공이 아닙니다.

기본 모델은 `gemini-3.1-flash-lite`입니다. 무료 구간은 프로젝트·모델별 한도가 있습니다([공식 가격표](https://ai.google.dev/gemini-api/docs/pricing#gemini-3.1-flash-lite), [한도](https://ai.google.dev/gemini-api/docs/rate-limits), 2026-12-04 확인). 유료 모델로 자동 전환하지 않습니다. Gemini에 전송하는 개인 식별 정보를 줄이지만, 민감하거나 기밀인 입력은 피하세요.

## 구현 및 한계

Next.js·React·TypeScript 화면, FastAPI, PostgreSQL, Playwright/Chromium 작업자, Poppler·Tesseract 문서 처리, Gemini 구조화 응답을 Docker Compose로 실행합니다. 에이전트·도구 호출은 미구현입니다.

| 출처 | 확인 범위 |
| --- | --- |
| 잡알리오 | 공개 공시·공식 첨부와 목록/분석 표본 |
| 사람인 | 공개 텍스트형 공고 표본, 미확보 공고는 보완 |
| 잡코리아 | 공개 상세 프레임과 단일 포지션 소개 프레임의 텍스트 표본, 일부 이미지. 다직군과 OCR은 원문 확인 필요 |
| Lever | 지원하는 공개 채용 피드, 국내 근무 확인 범위 |
| 원티드 | 무단 크롤링 제한 고지에 따라 자동 수집 보류. 공개 HTTP 접근 여부와 별개이며, 같은 URL에 자료 보완 가능 |

직접 분석은 사람인 상세·공유 URL의 `rec_idx`, 잡코리아 상세 `/Recruit/GI_Read/{id}`, 잡알리오 상세 `idx`를 사용합니다. 목록 수집은 필요하지 않습니다. 자동 본문 확보가 실패하면 같은 공고 상세에서 PDF·이미지·텍스트를 저장·추출하고 확인한 뒤 분석합니다. 로그인·접근 제한을 우회하지 않습니다.

JW는 공식 IT 자료를 보완한 표본, 한국수자원공사는 실제 우대조건 표 분리 후 분석한 표본입니다. 모든 공고 형식을 지원하지 않습니다. 다직군 귀속이 불명확한 조건은 제외될 수 있고, OCR과 모델 해석은 원문 대조가 필요합니다. 향후 개선: 템플릿별 추출률 및 근거 검증 강화.

```sh
docker compose exec -T api python -m unittest test_report test_catalog_capture test_document_input test_jobpilot.ModelContractTests
cd web && npm ci && npm run check
```

[Wiki](https://github.com/hansung-tutoring/JobPilot/wiki) · [저장소 내 상세 문서](docs/wiki/Home.md)
