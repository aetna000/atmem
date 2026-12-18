"""Session-history retrieval benchmark: AtMem history search against cocomem.

LongMemEval V1-S histories are written as Claude Code session files in one fake home
per question. Each system indexes that home and is asked the question; the score is
whether the evidence sessions come back in the top k. No model is called.
"""
