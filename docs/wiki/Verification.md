# 검증 및 알려진 한계

JW 공고의 공식 텍스트 보완·IT 직군 분리와 수자원공사 PDF 표 중복 분리 후 실제 Gemini 분석을 표본에서 확인했습니다. 파일 업로드는 격리 자료로 검사했습니다. 플랫폼의 모든 템플릿이나 OCR 품질을 보장하지 않습니다. `docker compose exec -T api python -m unittest test_report test_catalog_capture test_document_input test_jobpilot.ModelContractTests`로 외부 모델 호출 없이 검사합니다. 역사적 실패의 원본 모델 응답이 저장되지 않은 경우 진단 코드와 입력으로만 재현할 수 있습니다.
