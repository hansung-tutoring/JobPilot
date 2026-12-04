class ValidationIssue(ValueError):
    """Diagnostic fields are server-defined paths and enum-like codes, never model text."""

    def __init__(self, stage, path, code, ref=None):
        self.stage = stage
        self.path = path
        self.code = code
        self.ref = ref
        super().__init__(f"stage={stage} path={path} code={code}" + (f" ref={ref}" if ref is not None else ""))
