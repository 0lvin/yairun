import argparse
import sys

from .client import GeminiClient

CYAN = "\033[36m"
BLUE = "\033[34m"
RESET = "\033[0m"


def main():
    parser = argparse.ArgumentParser(
        description="Gemini Runner: Autonomous agent and skill execution engine with interactive user prompting."
    )
    parser.add_argument(
        "prompt",
        type=str,
        nargs="?",
        default=None,
        help="The prompt to send to Gemini.",
    )
    parser.add_argument(
        "--model",
        type=str,
        default=None,
        help="Model name (default: gemini-3.5-flash-lite).",
    )
    parser.add_argument(
        "--system-instruction",
        type=str,
        default=None,
        help="Optional system instruction for the model.",
    )
    parser.add_argument(
        "--temperature",
        type=float,
        default=0.7,
        help="Sampling temperature (default: 0.7).",
    )
    parser.add_argument(
        "--api-key",
        type=str,
        default=None,
        help="Gemini API key (or set GEMINI_API_KEY environment variable).",
    )

    args = parser.parse_args()

    try:
        with GeminiClient(api_key=args.api_key, model=args.model) as client:
            initial_prompt = args.prompt
            if not initial_prompt:
                try:
                    initial_prompt = input(f"{CYAN}Prompt: {RESET}").strip()
                except KeyboardInterrupt, EOFError:
                    print("\nExiting.")
                    sys.exit(0)

            if not initial_prompt:
                print("Error: Prompt cannot be empty.", file=sys.stderr)
                sys.exit(1)

            response = client.chat(
                prompt=initial_prompt,
                system_instruction=args.system_instruction,
                temperature=args.temperature,
            )
            print(f"{BLUE}{response}{RESET}")

            print("\n[Conversation mode active. Type 'exit', 'quit', or 'q' to stop.]")
            while True:
                try:
                    user_input = input(f"\n{CYAN}You: {RESET}")
                except KeyboardInterrupt, EOFError:
                    print("\nExiting conversation.")
                    break

                stripped = user_input.strip()
                if stripped.lower() in ("exit", "quit", "q"):
                    print("Exiting conversation.")
                    break
                if not stripped:
                    continue

                response = client.chat(
                    prompt=stripped,
                    system_instruction=args.system_instruction,
                    temperature=args.temperature,
                )
                print(f"\n{BLUE}Gemini: {response}{RESET}")
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
