"""The GPU half of art generation: a Modal app that returns raw PNG bytes.

Imported only by kpstudio.art when generating, because `modal` is an optional
dependency (pip install -e ".[art]", then `modal setup` once). Models: see kpstudio.art.MODELS.
No `from __future__ import annotations`: Modal reads the parameter types at runtime.
"""

# pyright: reportMissingImports=false
import io

import modal

from kpstudio.art import MODELS

CACHE = "/cache"    # model weights live here (a Modal Volume), so only the first run downloads
DEFAULT_VOLUME = "kwentong-pixel-weights"

image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install(
        "torch", "diffusers==0.43.0", "transformers", "accelerate", "peft",
        "safetensors", "sentencepiece", "protobuf", "Pillow",
    )
    .env({"HF_HOME": f"{CACHE}/hf"})
)
app = modal.App("kpstudio-art", image=image)


@app.cls(gpu="L4", volumes={CACHE: modal.Volume.from_name(DEFAULT_VOLUME, create_if_missing=True)},
         timeout=30 * 60, scaledown_window=60)
class PixelArt:
    model: str = modal.parameter(default="klein-plain")
    volume: str = modal.parameter(default=DEFAULT_VOLUME)
    strength: int = modal.parameter(default=0)   # percent of the LoRA; 0 keeps the model's lora_scale

    @modal.enter()
    def load(self):
        import torch

        cfg = MODELS[self.model]
        scale = self.strength / 100 or cfg["lora_scale"]
        if "klein" in cfg["base"]:
            from diffusers import Flux2KleinPipeline

            pipe = Flux2KleinPipeline.from_pretrained(
                cfg["base"], torch_dtype=torch.bfloat16, low_cpu_mem_usage=False)
            if cfg["lora"]:
                pipe.load_lora_weights(cfg["lora"], adapter_name="pixel")
                pipe.set_adapters(["pixel"], adapter_weights=[scale])
        else:
            from diffusers import AutoencoderKL, LCMScheduler, StableDiffusionXLPipeline

            vae = AutoencoderKL.from_pretrained("madebyollin/sdxl-vae-fp16-fix", torch_dtype=torch.float16)
            pipe = StableDiffusionXLPipeline.from_pretrained(
                cfg["base"], vae=vae, torch_dtype=torch.float16, variant="fp16")
            pipe.scheduler = LCMScheduler.from_config(pipe.scheduler.config)
            pipe.load_lora_weights("latent-consistency/lcm-lora-sdxl", adapter_name="lcm")
            pipe.load_lora_weights(cfg["lora"], adapter_name="pixel")
            pipe.set_adapters(["lcm", "pixel"], adapter_weights=[1.0, scale])
        self.pipe = pipe.to("cuda")
        modal.Volume.from_name(self.volume).commit()   # keep downloaded weights for next time

    @modal.method()
    def generate(self, prompt: str, seeds: list[int], size: int = 0, steps: int = 0, refs: list[bytes] | None = None) -> list[bytes]:
        import torch
        from PIL import Image

        cfg = MODELS[self.model]
        size = size or cfg["size"]
        extra = {"image": [Image.open(io.BytesIO(b)).convert("RGB") for b in refs]} if refs else {}   # klein only
        out = []
        for seed in seeds:
            img = self.pipe(
                prompt=prompt,
                num_inference_steps=steps or cfg["steps"],
                guidance_scale=cfg["guidance"],
                width=size, height=size,
                generator=torch.Generator("cuda").manual_seed(seed),
                **extra,
            ).images[0]
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            out.append(buf.getvalue())
        return out


def generate_many(jobs: list[tuple[str, list[int]]], model: str, gpu: str, volume: str,
                  strength: int = 0, size: int = 0, steps: int = 0, refs: list[list[bytes]] | None = None):
    """Run one ephemeral app and yield raw PNG bytes per (prompt, seeds) job, in order. Calls go
    one after another, so they share one warm container and the model loads once.
    Prints nothing, so it is safe inside the MCP server's stdio."""
    weights = modal.Volume.from_name(volume, create_if_missing=True)
    cls = PixelArt.with_options(gpu=gpu, volumes={CACHE: weights})  # pyright: ignore[reportAttributeAccessIssue]
    with app.run():
        worker = cls(model=model, volume=volume, strength=strength)
        for n, (prompt, seeds) in enumerate(jobs):
            yield worker.generate.remote(prompt, seeds, size, steps, refs[n] if refs else None)
