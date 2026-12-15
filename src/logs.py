class ExtractionEvents:
    def __init__(self, emit):
        self.emit = emit
        self.stages = []
        self.current_stage = None

    def log(self, message, level="info", source="application"):
        self.emit(
            {
                "type": "log",
                "data": {"source": source, "level": level, "message": str(message)},
            }
        )

    def set_stages(self, stages, current=None):
        self.stages = [{**stage, "status": "pending"} for stage in stages]
        self.current_stage = current
        if current is not None:
            self.set_stage(current)
        else:
            self.emit(
                {
                    "type": "stages",
                    "data": {"stages": self.stages, "current": self.current_stage},
                }
            )

    def set_stage(self, current, status="running"):
        self.current_stage = current
        for stage in self.stages:
            if stage["id"] == current:
                stage["status"] = status
            else:
                if stage["status"] == "running":
                    stage["status"] = "pending"
        self.emit(
            {
                "type": "stage",
                "data": {"stages": self.stages, "current": current, "status": status},
            }
        )


class YTDLPLogger:
    """\nCustom yt-dlp logger.\n\nRedirects yt-dlp\'s internal logging messages\ninto the shared ExtractionEvents system.\n\nThis allows yt-dlp messages to appear in the\nsame frontend log display as application messages.\n"""

    def __init__(self, events):
        self.events = events

    def debug(self, message):
        """\nCapture yt-dlp debug messages.\n\nyt-dlp can also send informational messages\nthrough this method.\n"""
        if message and message.strip():
            self.events.log(message, level="debug", source="yt-dlp")

    def warning(self, message):
        """\nCapture yt-dlp warnings.\n"""
        if message and message.strip():
            self.events.log(message, level="warning", source="yt-dlp")

    def error(self, message):
        """\nCapture yt-dlp errors.\n"""
        if message and message.strip():
            self.events.log(message, level="error", source="yt-dlp")
