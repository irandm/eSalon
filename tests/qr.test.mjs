import { test } from "node:test";
import assert from "node:assert/strict";
import QRCode from "qrcode";
import jsQR from "jsqr";
test("generated ticket QR round-trips through the scanner decoder", () => {
  const token = "550e8400-e29b-41d4-a716-446655440000";
  const qr = QRCode.create(token, { errorCorrectionLevel: "M" });
  const scale = 6,
    margin = 4,
    size = (qr.modules.size + margin * 2) * scale;
  const pixels = new Uint8ClampedArray(size * size * 4);
  pixels.fill(255);
  for (let y = 0; y < qr.modules.size; y++)
    for (let x = 0; x < qr.modules.size; x++)
      if (qr.modules.get(y, x))
        for (let dy = 0; dy < scale; dy++)
          for (let dx = 0; dx < scale; dx++) {
            const offset =
              (((y + margin) * scale + dy) * size + (x + margin) * scale + dx) *
              4;
            pixels[offset] = pixels[offset + 1] = pixels[offset + 2] = 0;
          }
  assert.equal(jsQR(pixels, size, size)?.data, token);
});
