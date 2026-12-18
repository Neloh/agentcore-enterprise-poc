# Wayfarer local UI

A chat page for trying the agents on your own machine. Offline: the answers come from the
scripted stub model, the supplier is a mock, and memory lives in the server process.

    .venv/bin/python ui/dev_server.py
    # open http://127.0.0.1:8765

What you see:
- Chat on the left, with suggested messages that exercise each path (memory, search, knowledge, booking, scope declines, human handoff).
- Agent activity: which agent called which tool in the last turn. Red means the policy blocked it.
- What I remember about you, with a Forget me button.
- Shared workspace notes the agents wrote.
- A sandbox button that simulates the payment provider confirming a payment.

Try the booking flow: "I want to book F-101", reply with the CONFIRM code, press "Simulate payment received", then "I have paid for F-101". Switch to Bob to see that he cannot see Alice's memory or use her code.

Local-only by design: binds to 127.0.0.1, rejects other Host headers, and only accepts JSON posts. The "signed in as" picker is a stand-in for Cognito and exists only here.
Not the production UI: there is no streaming, no real sign-in, and the replies are scripted, not from a real model.
