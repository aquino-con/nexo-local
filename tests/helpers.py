"""Apoio comum aos testes: runtime temporário, sem tocar nos dados reais."""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any

from app import config as config_module
from app.runtime import Runtime


class TempRuntime:
    """Runtime apontando para um diretório temporário e usando o motor demo."""

    def __init__(self, overrides: dict[str, Any] | None = None) -> None:
        self.dir = Path(tempfile.mkdtemp(prefix="nexo-test-"))
        base: dict[str, Any] = {
            "app": {
                "data_dir": str(self.dir),
                "inbox_dir": str(self.dir / "inbox"),
                "port": 0,
            },
            "llm": {"backend": "demo"},
        }
        if overrides:
            base = config_module.deep_merge(base, overrides)
        self.runtime = Runtime(base)

    def ingest(self, title: str, text: str) -> dict[str, Any]:
        return self.runtime.retriever.ingest_text(title, text, "teste")

    def close(self) -> None:
        try:
            self.runtime.store.close()
        finally:
            shutil.rmtree(self.dir, ignore_errors=True)


def sample_knowledge() -> str:
    return (
        "POLÍTICA DE DEVOLUÇÃO\n\n"
        "O cliente pode devolver o produto em até 7 dias corridos após o recebimento, "
        "desde que a embalagem esteja lacrada e a nota fiscal seja apresentada.\n\n"
        "DEFEITOS\n\n"
        "Produtos com defeito de fabricação têm prazo de 30 dias para reclamação, "
        "com laudo técnico. O frete de retorno, nesse caso, é pago pela loja.\n\n"
        "REEMBOLSO\n\n"
        "O estorno no cartão de crédito ocorre em até duas faturas. O Pix é devolvido em até 5 dias úteis."
    )
