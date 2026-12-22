from settings.loader import load


class Config:
    def __init__(self, *layers):
        self.data = load(*layers)

    def get(self, dotted):
        node = self.data
        for part in dotted.split("."):
            node = node[part]
        return node
