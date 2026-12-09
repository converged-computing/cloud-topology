#!/bin/bash
python3 run.py --backend aws --model us.anthropic.claude-opus-5-5 --limit 5
python3 score.py
python3 run.py --backend aws --model us.anthropic.claude-opus-5-5
python3 score.py
