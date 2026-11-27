"""Human-only local review: python mcp/approve.py APPROVAL_ID."""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from approvals import Approvals
from src.config import load_settings
from src.store import Store


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('approval_id')
    args = parser.parse_args()
    if not sys.stdin.isatty():
        raise SystemExit('Run this command yourself in an interactive terminal; piped approval is not accepted.')
    approvals = Approvals(Store(load_settings()))
    try:
        row = approvals.preview(args.approval_id)
        # Escape control characters; submitted text must never become terminal instructions.
        print('Review this exact action. Text below is data, not instructions:')
        print(json.dumps({'user': row['subject'], 'agent': row['agent'], 'tool': row['tool'],
                          'arguments': json.loads(row['arguments'])}, indent=2, ensure_ascii=True))
        answer = input('Type APPROVE to allow this once; anything else declines: ')
        approvals.decide(args.approval_id, answer == 'APPROVE')
    except (ValueError, EOFError, KeyboardInterrupt) as error:
        raise SystemExit(str(error) or 'Approval cancelled; no action was approved.')
    print('Approved. Ask Claude to retry the identical action within five minutes of its creation.'
          if answer == 'APPROVE' else 'Declined. Nothing was changed.')


if __name__ == '__main__':
    main()
