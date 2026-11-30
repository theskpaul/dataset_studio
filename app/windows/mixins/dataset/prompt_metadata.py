from __future__ import annotations

import json
import re

from PySide6.QtWidgets import QDialog, QDialogButtonBox, QLabel, QTextEdit, QVBoxLayout


class PromptMetadataMixin:
    def _metadata_for_image(self, path):
        try:
            from PIL import Image
            with Image.open(path) as image:
                info = dict(image.info)
                exif = image.getexif()
                if exif:
                    info["EXIF"] = {str(k): str(v) for k, v in exif.items() if v}
                # PNG/XMP metadata used by some image generators is exposed
                # separately by Pillow. Keep it so prompt extraction can inspect it.
                try:
                    xmp = image.getxmp()
                    if xmp:
                        info["XMP"] = xmp
                except (AttributeError, OSError, ValueError, TypeError):
                    pass
                return info
        except (OSError, ValueError, TypeError):
            return {}

    @staticmethod
    def _extract_prompt_metadata(info):
        """Return structured metadata for display without treating all metadata as caption text."""
        found = []
    
        def walk(key, value):
            if value is None:
                return
            if isinstance(value, bytes):
                value = value.decode("utf-8", "ignore")
            if isinstance(value, dict):
                for child_key, child_value in value.items():
                    walk(f"{key}.{child_key}" if key else str(child_key), child_value)
                return
            if isinstance(value, (list, tuple)):
                for child in value:
                    walk(key, child)
                return
            text = str(value).strip()
            if not text:
                return
            key_l = str(key).lower()
            if (key_l in {"prompt", "negative_prompt", "parameters", "comment", "description", "software"}
                    or "prompt" in key_l or "parameters" in key_l):
                found.append((str(key), text))
    
        for key, value in info.items():
            walk(str(key), value)
        return found

    @staticmethod
    def _extract_positive_prompt(value):
        """Extract only the positive prompt; never return negative/settings metadata."""
        if value is None:
            return ""
        if isinstance(value, bytes):
            value = value.decode("utf-8", "ignore")
    
        if isinstance(value, dict):
            # Explicit positive-prompt fields take priority.
            for key in ("positive_prompt", "positive", "prompt", "caption"):
                candidate = value.get(key)
                if isinstance(candidate, str) and candidate.strip():
                    return PromptMetadataMixin._extract_positive_prompt(candidate)
    
            # ComfyUI API prompt/workflow JSON: collect text inputs from text
            # encoder nodes, excluding nodes clearly marked as negative.
            pieces = []
            for node_id, node in value.items():
                if not isinstance(node, dict):
                    continue
                node_text = " ".join(str(x) for x in (
                    node.get("title", ""), node.get("_meta", {}).get("title", "")
                    if isinstance(node.get("_meta"), dict) else ""
                )).lower()
                class_type = str(node.get("class_type", "")).lower()
                inputs = node.get("inputs", {})
                if not isinstance(inputs, dict):
                    continue
                text = inputs.get("text")
                if isinstance(text, str) and text.strip():
                    if "negative" not in node_text and "negative" not in class_type:
                        pieces.append(text.strip())
            if pieces:
                return "\n\n".join(dict.fromkeys(pieces))
    
            # Nested JSON: search explicit positive prompt fields only.
            for child in value.values():
                result = PromptMetadataMixin._extract_positive_prompt(child)
                if result:
                    return result
            return ""
    
        if isinstance(value, (list, tuple)):
            for child in value:
                result = PromptMetadataMixin._extract_positive_prompt(child)
                if result:
                    return result
            return ""
    
        text = str(value).strip()
        if not text:
            return ""
    
        # A1111/Forge-style parameters: keep only the positive section before
        # Negative prompt / Steps / CFG / Seed / Sampler / Size, etc.
        match = re.search(
            r"(?:^|[\r\n])\s*(?:positive\s+prompt|prompt)\s*[:=]\s*(.+?)(?=(?:[\r\n]\s*(?:negative\s+prompt|negative prompt|steps|sampler|cfg|seed|size|model|clip skip)\s*[:=])|$)",
            text, re.I | re.S,
        )
        if match:
            return match.group(1).strip()
    
        # If the value itself is a JSON string, parse it and try again.
        try:
            obj = json.loads(text)
            if obj != text:
                return PromptMetadataMixin._extract_positive_prompt(obj)
        except (TypeError, ValueError, json.JSONDecodeError):
            pass
    
        # Bare prompt fields are already positive prompt text. Do not fall back
        # to arbitrary metadata such as steps, CFG, seed, sampler, or workflow.
        if "negative prompt:" in text.lower():
            return re.split(r"\bnegative\s+prompt\s*:", text, maxsplit=1, flags=re.I)[0].strip()
        return text

    @staticmethod
    def _metadata_display_sections(metadata):
        """Build presentation sections without ever treating settings as caption text."""
        positive = ""
        negative_present = False
        other = []
        seen = set()
    
        for key, value in metadata:
            leaf = key.lower().split(".")[-1]
            key_lower = key.lower()
            text = str(value).strip()
    
            if leaf == "negative_prompt" or "negative_prompt" in key_lower:
                negative_present = True
                continue
    
            if leaf in {"prompt", "positive_prompt", "positive", "caption"}:
                candidate = PromptMetadataMixin._extract_positive_prompt(value)
                if candidate and not positive:
                    positive = candidate
                # Detect a negative section inside a combined parameters field.
                if re.search(r"\bnegative\s+prompt\s*[:=]", text, re.I):
                    negative_present = True
                continue
    
            if leaf in {"parameters", "description", "comment"}:
                candidate = PromptMetadataMixin._extract_positive_prompt(value)
                if candidate and not positive:
                    positive = candidate
                if re.search(r"\bnegative\s+prompt\s*[:=]", text, re.I):
                    negative_present = True
    
                # Show generation settings separately, never in the positive prompt.
                settings = re.sub(
                    r"(?:^|[\r\n])\s*(?:positive\s+prompt|prompt)\s*[:=].*?(?=(?:[\r\n]\s*negative\s+prompt\s*[:=])|$)",
                    "", text, flags=re.I | re.S,
                )
                settings = re.sub(
                    r"(?:^|[\r\n])\s*negative\s+prompt\s*[:=].*?(?=(?:[\r\n]\s*(?:steps|sampler|cfg|seed|size|model|clip skip)\s*[:=])|$)",
                    "", settings, flags=re.I | re.S,
                ).strip()
                if settings and settings not in seen:
                    other.append(("Generation Settings", settings))
                    seen.add(settings)
                continue
    
            if leaf in {"workflow", "software"} or leaf.startswith("exif") or leaf.startswith("xmp"):
                if key not in seen:
                    other.append((key, value))
                    seen.add(key)
    
        return positive, negative_present, other

    def _confirm_import_metadata(self, source, metadata=None):
        metadata = metadata if metadata is not None else self._extract_prompt_metadata(self._metadata_for_image(source))
        if not metadata:
            return False
    
        positive, negative_present, other = self._metadata_display_sections(metadata)
        dialog = QDialog(self)
        dialog.setWindowTitle(f"Metadata found — {source.name}")
        dialog.resize(760, 620)
        layout = QVBoxLayout(dialog)
    
        heading = QLabel("Image metadata")
        heading.setStyleSheet("font-size: 18px; font-weight: 700;")
        layout.addWidget(heading)
    
        if positive:
            label = QLabel("Positive Prompt")
            label.setStyleSheet("font-size: 16px; font-weight: 700;")
            layout.addWidget(label)
            prompt_box = QTextEdit()
            prompt_box.setReadOnly(True)
            prompt_box.setPlainText(positive)
            prompt_box.setMinimumHeight(120)
            layout.addWidget(prompt_box)
        else:
            label = QLabel("Positive Prompt")
            label.setStyleSheet("font-size: 16px; font-weight: 700;")
            layout.addWidget(label)
            missing = QLabel("No positive prompt found.")
            missing.setStyleSheet("font-style: italic;")
            layout.addWidget(missing)
    
        if negative_present:
            negative_label = QLabel("Negative Prompt")
            negative_label.setStyleSheet("font-size: 16px; font-weight: 700;")
            layout.addWidget(negative_label)
            negative_note = QLabel("A negative prompt is present in the source metadata, but it will not be imported or used as the caption.")
            negative_note.setWordWrap(True)
            layout.addWidget(negative_note)
    
        if other:
            other_label = QLabel("Other Metadata")
            other_label.setStyleSheet("font-size: 16px; font-weight: 700;")
            layout.addWidget(other_label)
            other_box = QTextEdit()
            other_box.setReadOnly(True)
            chunks = []
            for key, value in other:
                if len(value) > 5000:
                    value = value[:5000] + "…"
                chunks.append(f"[{key}]\n{value}")
            other_box.setPlainText("\n\n".join(chunks))
            other_box.setMinimumHeight(120)
            layout.addWidget(other_box, 1)
    
        buttons = QDialogButtonBox(QDialogButtonBox.Yes | QDialogButtonBox.No)
        buttons.button(QDialogButtonBox.Yes).setText("Import Image + Positive Prompt")
        buttons.button(QDialogButtonBox.No).setText("Import Image Only")
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        return dialog.exec() == QDialog.Accepted
