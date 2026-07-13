"""
neo-agent · Stage 0 — 벌거벗은 에이전트 루프

이 파일이 하는 일은 딱 하나다:
    "모델이 도구를 그만 부를 때까지 계속 모델을 호출한다."

Codex의 4만 줄짜리 코어(run_turn)가 하는 일의 씨앗이 이 한 문장에 다 들어있다.
도구는 shell 하나뿐. 안전장치·컨텍스트 관리·서브에이전트는 전부 이후 단계에서 얹는다.
지금은 루프의 뼈대만 눈으로 보는 게 목표다.
"""

import subprocess

from dotenv import load_dotenv
from google import genai
from google.genai import types

load_dotenv()  # .env 의 GOOGLE_API_KEY 를 환경변수로 읽어들인다

MODEL = "gemini-2.5-flash"  # 바꾸고 싶으면 이 한 줄만

SYSTEM = """You are neo, a minimal coding agent running in a terminal on the user's machine.
You can run shell commands with the run_shell tool to inspect and change the filesystem.
Work step by step: run a command, look at its output, then decide the next command.
When the task is done, stop calling tools and reply to the user in plain text.
Answer in Korean."""


# ─────────────────────────────────────────────────────────────
# 1. 도구(tool) — 실제로 실행되는 파이썬 함수
# ─────────────────────────────────────────────────────────────
def run_shell(command: str) -> str:
    """셸 명령을 실행하고 stdout+stderr 를 문자열로 돌려준다."""
    # Stage 0 은 '순수한 루프'가 목표라 승인 절차 없이 바로 실행한다.
    # 대신 무엇을 실행하는지 눈에 보이게 찍고, 폭주하지 않도록 타임아웃만 건다.
    # (실행 전 사용자 승인 = Stage 2 에서 추가)
    print(f"\033[90m$ {command}\033[0m")
    try:
        result = subprocess.run(
            command,
            shell=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except subprocess.TimeoutExpired:
        return "error: command timed out after 30s"

    output = (result.stdout or "") + (result.stderr or "")
    output = output.strip() or "(no output)"
    # 출력이 너무 길면 컨텍스트가 터지므로 잘라낸다 (Codex 의 head/tail 절단과 같은 이유)
    if len(output) > 4000:
        output = output[:2000] + "\n...(truncated)...\n" + output[-2000:]
    return output


# 모델에게 "이런 도구가 있다"고 보여줄 스키마(선언).
# 실제 함수(run_shell)와 이 선언은 별개다 — 선언은 모델용, 함수는 우리용.
SHELL_TOOL = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="run_shell",
            description="Run a shell command and return its combined stdout and stderr.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "command": {
                        "type": "string",
                        "description": "The shell command to execute, e.g. 'ls -la'.",
                    }
                },
                "required": ["command"],
            },
        )
    ]
)

# 도구 이름 → 실제 함수. 모델이 부른 이름을 여기서 찾아 실행한다.
TOOLS = {"run_shell": run_shell}


# ─────────────────────────────────────────────────────────────
# 2. 루프 — 이 함수가 에이전트의 전부다
# ─────────────────────────────────────────────────────────────
def run_turn(client, history):
    """
    history(지금까지의 대화 전체)를 받아, 모델이 도구를 그만 부를 때까지 돈다.
    한 바퀴 = 모델 호출 1번 + (있으면) 도구 실행.
    """
    while True:
        response = client.models.generate_content(
            model=MODEL,
            contents=history,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM,
                tools=[SHELL_TOOL],
                # 자동 실행 끄기 = 도구 실행을 '우리가' 직접 한다. 루프가 보여야 하니까.
                automatic_function_calling=types.AutomaticFunctionCallingConfig(
                    disable=True
                ),
            ),
        )

        # 모델의 이번 턴 응답을 history 에 그대로 쌓는다.
        # (도구 호출도 이 안에 들어있고, 다음 호출 때 모델이 자기가 뭘 불렀는지 기억하게 됨)
        history.append(response.candidates[0].content)

        # 모델이 말로 한 부분이 있으면 보여준다 (도구를 부르기 전 '생각'일 수도 있음).
        # response.text 대신 파트에서 직접 뽑는다 — 함수호출이 섞여 있을 때 나는 SDK 경고를 피하려고.
        text = "".join(p.text for p in response.candidates[0].content.parts if p.text)
        if text:
            print(f"\n🤖 {text}\n")

        calls = response.function_calls
        if not calls:
            # ── 도구를 안 불렀다 = 이번 턴 끝. 루프 종료. ──
            # Codex 의 needs_follow_up == False 와 정확히 같은 지점.
            return

        # ── 도구를 불렀다 = 실행하고 결과를 history 에 넣은 뒤 루프 반복 ──
        tool_result_parts = []
        for call in calls:
            fn = TOOLS.get(call.name)
            if fn is None:
                result = f"error: unknown tool '{call.name}'"
            else:
                try:
                    result = fn(**dict(call.args))
                except Exception as e:  # 예외를 던지지 않고 모델이 보게 돌려준다
                    result = f"error: {e}"

            tool_result_parts.append(
                types.Part.from_function_response(
                    name=call.name,
                    response={"result": result},
                )
            )

        # 도구 결과들을 history 에 추가. 다음 바퀴에서 모델이 이걸 보고 다음 행동을 정한다.
        history.append(types.Content(role="tool", parts=tool_result_parts))


# ─────────────────────────────────────────────────────────────
# 3. REPL — 사용자 입력을 받아 루프를 돌리는 껍데기
# ─────────────────────────────────────────────────────────────
def main():
    client = genai.Client()  # GOOGLE_API_KEY 를 환경변수에서 자동으로 읽음
    history = []  # 대화 전체. 이 리스트 하나가 에이전트의 '기억'이다.

    print(f"neo-agent (Stage 0) · {MODEL}\n종료: Ctrl-C 또는 'exit'\n")
    while True:
        try:
            user_input = input("👤 ")
        except (EOFError, KeyboardInterrupt):
            print("\nbye")
            break
        if user_input.strip() in {"exit", "quit"}:
            break
        if not user_input.strip():
            continue

        history.append(
            types.Content(role="user", parts=[types.Part.from_text(text=user_input)])
        )
        run_turn(client, history)


if __name__ == "__main__":
    main()
