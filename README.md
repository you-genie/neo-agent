# neo-agent

Claude Code나 Codex 같은 코딩 에이전트가 안에서 어떻게 도는지 이해하기 위해,
**밑바닥부터 아주 단순한 구조로 시작해 한 단계씩 복잡도를 올려가며** 직접 만들어보는 학습용 프로젝트.

원칙:
- **이해가 먼저.** 파편화/추상화를 과할 정도로 걷어내고, 루프가 눈에 보이게.
- **한 단계 = 한 레이어.** 각 단계는 딱 하나의 개념만 추가한다.
- 단일 파일로 버틸 수 있을 때까지 파일을 쪼개지 않는다.

## 핵심 통찰

openai/codex CLI를 뜯어보고 얻은 결론: **코어 루프는 불리언 하나로 요약된다.**

> "모델이 도구를 그만 부를 때까지 계속 모델을 호출한다."

Codex의 `run_turn`(수만 줄 코어)에서 오토-compaction·재시도·병렬·멀티에이전트를
다 걷어내면 정확히 이 루프만 남는다. 복잡도는 루프가 아니라 그 **주변 레이어**에 있다.

## 로드맵

| 단계 | 추가하는 레이어 | Codex의 대응 |
|------|----------------|-------------|
| **Stage 0** | 벌거벗은 루프 (shell 도구 1개) | `run_turn` / `needs_follow_up` |
| Stage 1 | 도구 계약 (read/write/edit, edit는 먼저 read + 정확한 문자열 매칭 강제) | `apply_patch` |
| Stage 2 | 안전 레이어 (실행 전 승인 정책) | `safety.rs` |
| Stage 3 | 컨텍스트 관리 (시스템 프롬프트 분리 + 환경 주입 + compaction) | `WorldState` / `compact.rs` |
| Stage 4 | 서브에이전트 / MCP | 멀티에이전트, MCP |

## 실행

```bash
uv sync
uv run python neo.py
```

`GOOGLE_API_KEY`가 필요하다. 프로젝트 루트에 `.env`를 만들고 넣는다 (`.env`는 gitignore됨):

```
GOOGLE_API_KEY=...
```

## 기술 스택

- Python 단일 파일 + [uv](https://docs.astral.sh/uv/)
- Google Gemini (`google-genai` SDK, 기본 모델 `gemini-2.5-flash`)
- 수동 함수호출(`automatic_function_calling` disable)로 루프를 직접 노출

## Stage 0 — 벌거벗은 루프

전체가 [`neo.py`](neo.py) 한 파일. 구조는 네 블록:

1. **준비물** — `.env` 로드, 모델명, 시스템 프롬프트
2. **도구** — `run_shell` 함수 + 모델용 스키마 선언 (도구는 "실제 함수"와 "선언" 두 개로 존재)
3. **루프** (`run_turn`) — 모델 호출 → 응답을 history에 append → 도구 안 불렀으면 종료, 불렀으면 실행 후 결과를 history에 append하고 반복
4. **REPL** — 사용자 입력을 받아 루프를 돌리는 껍데기

`history` 리스트 하나가 에이전트의 전체 "기억"이고, 매 호출마다 통째로 모델에 넘어간다.
