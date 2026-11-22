"""Structured JSON logging for Jarvis.

Every record becomes one JSON object on one line, so the terminal and
data/logs/jarvis.log share a format a human can skim and a tool can parse:
timestamp, level, logger, a stable event name and the call site's fields.

Call sites that care about fields use log_event(); plain logger.info() calls
still work and their formatted message becomes the event.
"""
import json
import logging
import time


class JsonFormatter(logging.Formatter):
    """Render one log record as a single JSON line."""

    def format(self, record):
        payload = {
            'ts': time.strftime('%Y-%m-%dT%H:%M:%S', time.localtime(record.created))
                  + f'.{int(record.msecs):03d}',
            'level': record.levelname,
            'logger': record.name,
            'event': getattr(record, 'jarvis_event', None) or record.getMessage(),
        }
        fields = getattr(record, 'jarvis_fields', None)
        if fields:
            payload.update(fields)
        if record.exc_info:
            payload['error'] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


def log_event(logger, event, **fields):
    """Log one named event with arbitrary fields attached."""
    logger.info(event, extra={'jarvis_event': event, 'jarvis_fields': fields})
