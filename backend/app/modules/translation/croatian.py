import json
from functools import lru_cache
from pathlib import Path

from app.modules.translation.aliyun_mt import AliyunMTError


class CroatianModel:
    def __init__(self, folder: Path) -> None:
        import numpy as np
        import onnxruntime
        import sentencepiece

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = 2
        options.inter_op_num_threads = 1
        cpu = {"providers": ["CPUExecutionProvider"]}
        self.encoder = onnxruntime.InferenceSession(str(folder / "encoder_model_quantized.onnx"), options, **cpu)
        self.decoder = onnxruntime.InferenceSession(str(folder / "decoder_model_quantized.onnx"), options, **cpu)
        self.english = sentencepiece.SentencePieceProcessor(model_file=str(folder / "source.spm"))
        self.croatian = sentencepiece.SentencePieceProcessor(model_file=str(folder / "target.spm"))
        self.vocabulary = json.loads((folder / "vocab.json").read_text(encoding="utf-8"))
        self.pieces = {index: piece for piece, index in self.vocabulary.items()}
        self.pad = self.vocabulary["<pad>"]
        self.end = self.vocabulary["</s>"]
        self.unknown = self.vocabulary["<unk>"]
        self.croatian_prefix = self.vocabulary[">>hrv<<"]
        self.np = np

    def translate(self, text: str) -> str:
        ids = [self.vocabulary.get(piece, self.unknown) for piece in self.english.encode(text, out_type=str)]
        if len(ids) > 384:
            middle = len(text) // 2
            split = max(text.rfind(" ", middle - 64, middle), middle - 64)
            return self.translate(text[:split]) + " " + self.translate(text[split:].strip())
        np = self.np
        encoded = np.array([[self.croatian_prefix, *ids, self.end]], dtype=np.int64)
        attention = np.ones_like(encoded)
        hidden, = self.encoder.run(["last_hidden_state"], {"input_ids": encoded, "attention_mask": attention})
        output = [self.pad]
        for _ in range(min(448, max(18, len(ids) * 3))):
            logits, = self.decoder.run(["logits"], {
                "input_ids": np.array([output], dtype=np.int64),
                "encoder_attention_mask": attention, "encoder_hidden_states": hidden,
            })
            scores = logits[0, -1]
            scores[self.pad] = -np.inf
            scores[self.unknown] = -np.inf
            token = int(scores.argmax())
            if token == self.end:
                break
            output.append(token)
        return self.croatian.decode([self.pieces[index] for index in output[1:]]).strip()


@lru_cache(maxsize=1)
def open_croatian_model(folder: Path) -> CroatianModel:
    try:
        return CroatianModel(folder)
    except Exception:
        raise AliyunMTError("croatian_model_unavailable") from None


class CroatianSourceModel:
    def __init__(self, folder: Path) -> None:
        import ctranslate2
        import sentencepiece

        self.model = ctranslate2.Translator(str(folder), device="cpu", compute_type="int8", intra_threads=2)
        self.source = sentencepiece.SentencePieceProcessor(model_file=str(folder / "source.spm"))
        self.english = sentencepiece.SentencePieceProcessor(model_file=str(folder / "target.spm"))

    def translate(self, text: str) -> str:
        ids = self.source.encode(text, out_type=str)
        result = self.model.translate_batch([[*ids, "</s>"]], beam_size=3, max_input_length=0)[0]
        return self.english.decode(result.hypotheses[0]).strip()


@lru_cache(maxsize=1)
def open_croatian_source_model(folder: Path) -> CroatianSourceModel:
    try:
        return CroatianSourceModel(folder)
    except Exception:
        raise AliyunMTError("croatian_model_unavailable") from None
