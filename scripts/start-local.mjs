import { spawn } from "node:child_process";
import { mkdir, open, writeFile } from "node:fs/promises";
import { createConnection } from "node:net";
import { fileURLToPath } from "node:url";
const root = fileURLToPath(new URL("../", import.meta.url));
const port = Number(process.env.PORT || 3000);
if (!Number.isInteger(port) || port < 1024 || port > 65535)
  throw new Error("Invalid PORT");
const url = `http://127.0.0.1:${port}`;
const listening = () =>
  new Promise((resolve) => {
    const socket = createConnection({ host: "127.0.0.1", port });
    socket.once("connect", () => {
      socket.destroy();
      resolve(true);
    });
    socket.once("error", () => resolve(false));
    socket.setTimeout(800, () => {
      socket.destroy();
      resolve(false);
    });
  });
if (!(await listening())) {
  await mkdir(new URL("../.local/", import.meta.url), { recursive: true });
  const stdout = await open(
    new URL("../.local/dev.stdout.log", import.meta.url),
    "a",
  );
  const stderr = await open(
    new URL("../.local/dev.stderr.log", import.meta.url),
    "a",
  );
  const child = spawn(
    process.execPath,
    [
      "node_modules/next/dist/bin/next",
      "dev",
      "--hostname",
      "127.0.0.1",
      "--port",
      String(port),
    ],
    {
      cwd: root,
      windowsHide: true,
      detached: true,
      stdio: ["ignore", stdout.fd, stderr.fd],
    },
  );
  child.on("error", (error) => {
    console.error(error.message);
    process.exitCode = 1;
  });
  child.unref();
  await stdout.close();
  await stderr.close();
  await writeFile(
    new URL("../.local/dev.pid", import.meta.url),
    String(child.pid),
  );
  for (let attempt = 0; attempt < 40 && !(await listening()); attempt++)
    await new Promise((resolve) => setTimeout(resolve, 500));
}
if (!(await listening()))
  throw new Error("Server did not start. Read .local/dev.stderr.log.");
const page = await fetch(`${url}/login/`, {
  signal: AbortSignal.timeout(45000),
});
if (!page.ok || !(await page.text()).includes("e Salon"))
  throw new Error(
    "This port is occupied by another service. Choose a different PORT.",
  );
console.log(`e Salon: ${url}/\nCustomers: ${url}/customer/`);
