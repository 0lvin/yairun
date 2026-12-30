"""Command-line interface for interactive Gemini conversations."""

import argparse
import logging
import readline
import sys

from .client import GeminiClient

CYAN = "\033[36m"
BLUE = "\033[34m"
RESET = "\033[0m"
COMMANDS = ["/skills", "/agents"]


def completer(text, state):
    options = [cmd for cmd in COMMANDS if cmd.startswith(text)]
    return options[state] if state < len(options) else None


def main():
    """Parse command-line arguments and run the interactive conversation."""

    readline.set_completer(completer)
    readline.parse_and_bind("tab: complete")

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
    parser.add_argument(
        "--thoughts",
        action="store_true",
        default=False,
        help="Enable returning/showing model thoughts/reasoning (default: disabled).",
    )
    parser.add_argument(
        "--thinking-level",
        "--thinkingLevel",
        type=str,
        default=None,
        help="Thinking level for model reasoning (e.g. LOW, MEDIUM, HIGH or budget).",
    )
    parser.add_argument(
        "--log-level",
        type=str,
        default="WARNING",
        help="Logging level (default: WARNING).",
    )
    parser.add_argument(
        "--global-agents",
        action="store_true",
        help="Also discover agent profiles from ~/.agents/agents.",
    )

    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.WARNING),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stderr,
    )

    try:
        with GeminiClient(
            api_key=args.api_key,
            model=args.model,
            thoughts=args.thoughts,
            thinking_level=args.thinking_level,
            include_global_agents=args.global_agents,
        ) as client:
            initial_prompt = args.prompt
            print("\n[Conversation mode active. Type 'exit', 'quit', or 'q' to stop.]")
            while True:
                try:
                    if initial_prompt:
                        user_input = initial_prompt
                        initial_prompt = ""
                    else:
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

                if stripped.lower().startswith("/skills"):
                    tokens = stripped.split()
                    if len(tokens) == 1 or tokens[1].lower() in ("list",):
                        skills = client.skill_manager.list_skills()
                        print(f"\n{CYAN}Available Skills ({len(skills)}):{RESET}")
                        if not skills:
                            print("  (No skills found in .agents/ or skills/)")
                        for s in skills:
                            is_active = s.name in client.skill_manager.active_skills
                            status = " [ACTIVE]" if is_active else ""
                            print(
                                f"  - {BLUE}{s.name}{RESET}{status}: {s.description} ({s.path})"
                            )
                        continue
                    elif tokens[1].lower() == "reload":
                        client.skill_manager.reload()
                        reloaded = client.skill_manager.list_skills()
                        if client.skill_manager.reload_had_errors:
                            print(
                                f"\n{CYAN}Reloaded {len(reloaded)} skills with warnings:{RESET}"
                            )
                        else:
                            print(
                                f"\n{CYAN}Reloaded {len(reloaded)} skills successfully:{RESET}"
                            )
                        for skill in reloaded:
                            print(f"  - {BLUE}{skill.name}{RESET}")
                        continue
                    elif tokens[1].lower() in ("info", "show"):
                        if len(tokens) < 3:
                            print("Usage: /skills info <name>")
                            continue
                        s_name = " ".join(tokens[2:])
                        skill = client.skill_manager.get_skill(s_name)
                        if skill:
                            print(f"\n{CYAN}Skill: {skill.name}{RESET}")
                            print(f"Path: {skill.path}")
                            print(f"Description: {skill.description}")
                            print(f"Content:\n{skill.content}")
                        else:
                            print(
                                f"Error: Skill '{s_name}' not found.", file=sys.stderr
                            )
                        continue
                    elif tokens[1].lower() in ("deactivate", "remove"):
                        if len(tokens) < 3:
                            print("Usage: /skills deactivate <name>")
                            continue
                        s_name = " ".join(tokens[2:])
                        if client.skill_manager.deactivate_skill(s_name):
                            print(f"\n{CYAN}Deactivated skill: {s_name}{RESET}")
                        else:
                            print(
                                f"Error: Skill '{s_name}' is not active.",
                                file=sys.stderr,
                            )
                        continue
                    elif tokens[1].lower() in ("activate", "use"):
                        if len(tokens) < 3:
                            print("Usage: /skills activate <name>")
                            continue
                        s_name = " ".join(tokens[2:])
                        skill = client.skill_manager.activate_skill(s_name)
                        if skill:
                            print(f"\n{CYAN}Activated skill: {skill.name}{RESET}")
                        else:
                            print(
                                f"Error: Skill '{s_name}' not found.", file=sys.stderr
                            )
                        continue
                    else:
                        s_name = tokens[1]
                        skill = client.skill_manager.activate_skill(s_name)
                        if skill:
                            print(f"\n{CYAN}Activated skill: {skill.name}{RESET}")
                        else:
                            print(
                                f"Error: Skill '{s_name}' not found. (Try '/skills list')",
                                file=sys.stderr,
                            )
                        continue

                if stripped.lower().startswith("/agents"):
                    tokens = stripped.split()
                    if len(tokens) == 1 or tokens[1].lower() in ("list",):
                        agents = client.agent_manager.list_agents()
                        print(f"\n{CYAN}Available Agents ({len(agents)}):{RESET}")
                        if not agents:
                            print("  (No agents found in .agents/agents/ or agents/)")
                        for a in agents:
                            active = client.agent_manager.active_agents.get(a.name)
                            is_active = active is not None and active.id == a.id
                            status = " [ACTIVE]" if is_active else ""
                            ambiguous = (
                                sum(other.name == a.name for other in agents) > 1
                            )
                            identifier = f" [ID: {a.id}]" if ambiguous else ""
                            print(
                                f"  - {BLUE}{a.name}{RESET}{status}: {a.description} ({a.path}){identifier}"
                            )
                        continue
                    elif tokens[1].lower() == "reload":
                        client.agent_manager.reload()
                        reloaded = client.agent_manager.list_agents()
                        if client.agent_manager.reload_had_errors:
                            print(
                                f"\n{CYAN}Reloaded {len(reloaded)} agents with warnings:{RESET}"
                            )
                        else:
                            print(
                                f"\n{CYAN}Reloaded {len(reloaded)} agents successfully:{RESET}"
                            )
                        for agent in reloaded:
                            print(f"  - {BLUE}{agent.name}{RESET}")
                        continue
                    elif tokens[1].lower() in ("info", "show"):
                        if len(tokens) < 3:
                            print("Usage: /agents info <name>")
                            continue
                        a_name = " ".join(tokens[2:])
                        agent = client.agent_manager.get_agent(a_name)
                        if agent:
                            print(f"\n{CYAN}Agent: {agent.name}{RESET}")
                            print(f"Path: {agent.path}")
                            print(f"Description: {agent.description}")
                            print(f"Content:\n{agent.content}")
                        else:
                            print(
                                f"Error: Agent '{a_name}' not found.", file=sys.stderr
                            )
                        continue
                    elif tokens[1].lower() in ("deactivate", "remove"):
                        if len(tokens) < 3:
                            print("Usage: /agents deactivate <name>")
                            continue
                        a_name = " ".join(tokens[2:])
                        if client.agent_manager.deactivate_agent(a_name):
                            print(f"\n{CYAN}Deactivated agent: {a_name}{RESET}")
                        else:
                            print(
                                f"Error: Agent '{a_name}' is not active.",
                                file=sys.stderr,
                            )
                        continue
                    elif tokens[1].lower() in ("activate", "use"):
                        if len(tokens) < 3:
                            print("Usage: /agents activate <name>")
                            continue
                        a_name = " ".join(tokens[2:])
                        agent = client.agent_manager.activate_agent(a_name)
                        if agent:
                            print(f"\n{CYAN}Activated agent: {agent.name}{RESET}")
                        else:
                            print(
                                f"Error: Agent '{a_name}' not found.", file=sys.stderr
                            )
                        continue
                    else:
                        a_name = tokens[1]
                        agent = client.agent_manager.activate_agent(a_name)
                        if agent:
                            print(f"\n{CYAN}Activated agent: {agent.name}{RESET}")
                        else:
                            print(
                                f"Error: Agent '{a_name}' not found. (Try '/agents list')",
                                file=sys.stderr,
                            )
                        continue

                if stripped.lower() in ("/compress", "/compact"):
                    try:
                        print(f"\n{CYAN}[Compressing conversation history...]{RESET}")
                        summary = client.compress_history(temperature=args.temperature)
                        print(
                            f"\n{CYAN}Conversation history compressed successfully.{RESET}"
                        )
                        print(f"\n{BLUE}Summary:{RESET}\n{summary}")
                    except Exception as e:
                        print(f"Error compressing history: {e}", file=sys.stderr)
                    continue

                if stripped.lower() in ("/clear", "/reset"):
                    client.clear_history()
                    print(f"\n{CYAN}[Conversation history cleared.]{RESET}")
                    continue

                response = client.chat(
                    prompt=stripped,
                    system_instruction=args.system_instruction,
                    temperature=args.temperature,
                )
                print(f"\n{BLUE}Gemini:{RESET} {response}")
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
