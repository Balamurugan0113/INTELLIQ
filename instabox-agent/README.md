# INTELLIQ AI Help Desk Agent (`instabox.sh`)

Runs the page-grounded **INTELLIQ AI** help desk agent on the `instabox.sh` sandbox using FastAPI + local Ollama (`qwen2.5:3b`), answering strictly from live website context with zero hardcoded answers.

## Deployment Details
- **Sandbox Machine**: `m_agrdz2xqha3rmzbcgsidhqbsbe` (`bala-1`)
- **Remote Directory**: `/data/workspace/intelliq-ai`
- **Model Storage**: `/data/ollama/models` (`qwen2.5:3b`, `qwen2.5:1.5b`)
- **Systemd Services**: `ollama.service`, `intelliq-ai.service`
- **Local Port**: `8085`
- **Public HTTPS Endpoint**: `https://8085-agrdz2xqha3rmzbcgsidhqbsbe.instabox.tech`

## Useful Commands via SSH
```bash
ssh -p 2222 ibssh_5ws2no5tfycyptzm5h73o5ha6m@ssh.instabox.sh
sudo systemctl status ollama intelliq-ai
sudo journalctl -u intelliq-ai -f
instabox-port list
```

## Optional Cloud LLM Override
Edit `/data/workspace/intelliq-ai/.env` and set `GEMINI_API_KEY`, `OPENAI_API_KEY`, or `GROQ_API_KEY`, then run:
```bash
sudo systemctl restart intelliq-ai
```
