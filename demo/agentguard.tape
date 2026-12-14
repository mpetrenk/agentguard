# agentguard terminal demo. Render from the repo root with:  vhs demo/agentguard.tape
# Requires: vhs, ttyd, ffmpeg, the repo venv at .venv, and LEANRDF_BIN set
# in the environment that runs vhs (or a binary installed by `agentguard setup`).

Output demo/agentguard-demo.mp4
Output demo/agentguard-demo.gif

Require agentguard

Set Shell bash
Set FontSize 20
Set Width 1600
Set Height 1000
Set Padding 30
Set Theme "Catppuccin Mocha"
Set TypingSpeed 35ms
Set WindowBar Colorful
Env BASH_SILENCE_DEPRECATION_WARNING "1"

Hide
Type "source .venv/bin/activate && cd examples/rooms" Enter
Type `show() { python3 ../../demo/show.py; }` Enter
Type `P='{"id":"bot-1","role":"booking_assistant"}'` Enter
Type `export PS1='\n\[\e[1;35m\]rooms \[\e[0m\]$ '` Enter
Sleep 500ms
Type "clear" Enter
Sleep 500ms
Show

Type "# agentguard: guardrails for AI agents, compiled from your own documents" Enter
Sleep 1s
Type "# 1. A plain-English policy and an OWL ontology are the only inputs" Enter
Sleep 500ms
Type "cat policies/booking-policy.md" Enter
Sleep 4s

Type "# 2. 'agentguard build' compiled them to Cedar (actions) and SMT rules (limits)" Enter
Sleep 500ms
Type "fold -s -w 105 build/policies.cedar; echo" Enter
Sleep 6s
Type "clear" Enter
Sleep 500ms

Type "# 3. An agent asks to book room1 for intern Ian, 2 hours" Enter
Sleep 500ms
Type `agentguard action book_room room=room1 employee=ian hours=2 --principal "$P" | show` Enter
Sleep 4s

Type "# 4. Same request for 4 hours: Z3 proves it breaks the 2-hour limit" Enter
Sleep 500ms
Type `agentguard action book_room room=room1 employee=ian hours=4 --principal "$P" | show` Enter
Sleep 5s

Type "# 5. Ian asks for the boardroom: Cedar denies it, only managers may book it" Enter
Sleep 500ms
Type `agentguard action book_room room=board employee=ian hours=1 --principal "$P" | show` Enter
Sleep 5s
Type "clear" Enter
Sleep 500ms

Type "# 6. Every fact behind a decision is certified by a LeanRDF proof" Enter
Sleep 500ms
Type "agentguard facts board | show" Enter
Sleep 4s

Type "# 7. Run the example's test cases" Enter
Sleep 500ms
Type "python ../run_cases.py . | grep -E '^(ALLOW|DENY|ERROR)|expected'" Enter
Sleep 6s
Type "clear" Enter
Sleep 500ms

Type `echo 'pip install "agentguard[server] @ git+https://github.com/mpetrenk/agentguard"'` Enter
Sleep 500ms
Type "echo 'https://github.com/mpetrenk/agentguard'" Enter
Sleep 5s
