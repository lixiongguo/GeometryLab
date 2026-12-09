const { app, BrowserWindow, ipcMain } = require("electron");
const { spawn } = require("child_process");
const fs = require("fs");
const path = require("path");
const { createStaticServer, listen } = require("./static-server");
const { createProfiler } = require("./profile");

const repoRoot = path.resolve(__dirname, "..");
const launcherPath = path.join(__dirname, "launcher.html");

let server = null;
let appPort = 0;
let profiler = null;
let latestProfile = null;
const nativeChildren = new Map();

// Windows 上本机实验是 Linux 二进制（WSL + WSLg），需要把 Windows 路径换成
// WSL 能识别的 /mnt/<drive>/... 形式，并通过 wsl 启动。
const isWindows = process.platform === "win32";

function toWslPath(winPath) {
  const text = String(winPath).replace(/\//g, "\\");
  const match = text.match(/^([A-Za-z]):\\(.*)$/);
  if (!match) return text.replace(/\\/g, "/");
  return "/mnt/" + match[1].toLowerCase() + "/" + match[2].replace(/\\/g, "/");
}

function quoteShell(text) {
  return '"' + String(text).replace(/"/g, '\\"') + '"';
}

function canBuild(tool) {
  return fs.existsSync(path.join(tool.cwd, "build.sh"));
}

function toolAvailable(tool) {
  if (!fs.existsSync(tool.cwd)) return false;
  return fs.existsSync(tool.bin) || canBuild(tool);
}

const cpuProject = path.join(repoRoot, "CPUPathTracing");
const fluidProject = path.join(repoRoot, "Fluid3d");
const curvatureProject = path.join(repoRoot, "ddg-exercises", "projects", "principal-curvature-field");
const vectorFieldProject = path.join(repoRoot, "ddg-exercises", "projects", "vector-field-decomposition");
const deformProject = path.join(repoRoot, "libIGL_deform");
const otProject = path.join(repoRoot, "OptimalTransport");

const nativeTools = [
  {
    id: "cpu-path-tracing-debug",
    thumb: "/Hub/thumbs/pathtracing.png",
    title: "路径追踪",
    intro: "自写 CPU 路径追踪器，BVH + MIS。默认看墙面上的焦散。",
    cwd: cpuProject,
    bin: path.join(cpuProject, "build", "release", "debug_gui")
  },
  {
    id: "fluid3d",
    thumb: "/Hub/thumbs/fluid.png",
    title: "流体模拟",
    intro: "半拉格朗日平流加压投影的自由液面模拟。默认看液面粒子。",
    cwd: fluidProject,
    bin: path.join(fluidProject, "build", "release", "viewer")
  },
  {
    id: "principal-curvature-field",
    thumb: "/Hub/thumbs/vectorfield.png",
    title: "向量场",
    intro: "点「计算过程」查看曲率场、tree-cotree、Hodge 分解、调和基和奇异点联络。默认看橙蓝流线。",
    cwd: vectorFieldProject,
    bin: path.join(vectorFieldProject, "build", "bin", "main")
  },
  {
    id: "simple-param",
    thumb: "/Hub/thumbs/param.png",
    title: "参数化",
    intro: "七种参数化并排对比。默认看棋盘格与粉色切缝。",
    cwd: curvatureProject,
    bin: path.join(curvatureProject, "build", "bin", "simple_param")
  },
  {
    id: "cone-unwrap",
    thumb: "/Hub/thumbs/cone.png",
    title: "锥奇异点展开",
    intro: "锥奇异点约束下的四种展开对比。开窗自动布锥点并展开。",
    cwd: curvatureProject,
    bin: path.join(curvatureProject, "build", "bin", "cone_unwrap")
  },
  {
    id: "hof-unwrap",
    thumb: "/Hub/thumbs/hof.png",
    title: "全纯 1-形式",
    intro: "全纯 1-形式共形展开。开窗自动展开，默认看粉色割缝。",
    cwd: curvatureProject,
    bin: path.join(curvatureProject, "build", "bin", "hof_unwrap")
  },
  {
    id: "mesh-deform",
    thumb: "/Hub/thumbs/deform.png",
    title: "几何变形",
    intro: "开窗自动在轮廓上放好固定点，手动选的固定点可以保存。可对比 MLS、ARAP、BD-LSCM 和 BDHM。",
    cwd: deformProject,
    bin: path.join(deformProject, "build", "mesh_deform")
  },
  {
    id: "neural-ot",
    thumb: "/Hub/thumbs/neuralot.png",
    group: "optimal-transport",
    title: "Neural OT",
    intro: "粒子从源分布流到目标分布。可切换三峰、圆环和双月形。",
    cwd: otProject,
    bin: path.join(otProject, "build", "release", "ot_examples"),
    args: ["neural"]
  },
  {
    id: "ot-interpolation",
    thumb: "/Hub/thumbs/interpolation.png",
    group: "optimal-transport",
    title: "OT 图像插值",
    intro: "火焰、云、海水各自从第一张变到第二张。可切换 AHT、Sinkhorn、FFT。",
    cwd: otProject,
    bin: path.join(otProject, "build", "release", "ot_examples"),
    args: ["interp"]
  },
  {
    id: "semi-discrete-ot",
    thumb: "/Hub/thumbs/semidiscrete.png",
    group: "optimal-transport",
    title: "半离散传输",
    intro: "源是连续灰度，目标收成有限个站点。窗口里分开标出输入、Power 图，以及权重在调整什么。",
    cwd: otProject,
    bin: path.join(otProject, "build", "release", "ot_examples"),
    args: ["semi"]
  },
  {
    id: "ot-measure",
    thumb: "/Hub/thumbs/otmeasure.png",
    group: "optimal-transport",
    title: "OT Measure · Curvling",
    intro: "用鹰图做二维测度近似：亮度是密度，一条等速、转角有界的曲线去盖住这片质量。",
    cwd: otProject,
    bin: path.join(otProject, "build", "release", "ot_examples"),
    args: ["curve"]
  },
  {
    id: "caustic-lens",
    thumb: "/Hub/thumbs/caustic.png",
    group: "optimal-transport",
    title: "焦散透镜",
    intro: "左边是透镜、光源和接收墙，右边是正交视角的仿真焦散。图片从 caustic_lens_data 下拉选择。",
    cwd: cpuProject,
    bin: path.join(cpuProject, "build", "release", "debug_gui")
  }
];

function nativeCatalog() {
  return nativeTools.map((tool) => {
    const available = toolAvailable(tool);
    return {
      id: tool.id,
      group: tool.group || "",
      title: tool.title,
      thumb: tool.thumb || "",
      intro: available ? tool.intro : "源码目录缺失，无法构建",
      available,
      state: available ? nativeState(tool.id) : "unavailable"
    };
  });
}

function nativeState(id) {
  const child = nativeChildren.get(id);
  if (child && child.exitCode === null && !child.killed) return "running";
  return "idle";
}

function runningTools() {
  const tools = [];
  for (const [id, child] of nativeChildren) {
    if (!child || child.exitCode !== null || child.killed) continue;
    const tool = nativeTools.find((item) => item.id === id);
    tools.push({ id, title: tool ? tool.title : id, pid: child.pid });
  }
  return tools;
}

function broadcast(channel, payload) {
  for (const win of BrowserWindow.getAllWindows()) {
    if (!win.isDestroyed()) win.webContents.send(channel, payload);
  }
}

function compileNative(tool) {
  return new Promise((resolve, reject) => {
    let child;
    if (isWindows) {
      const script = "cd " + quoteShell(toWslPath(tool.cwd)) + " && ./build.sh gui-build";
      child = spawn("wsl", ["--", "bash", "-lc", script]);
    } else {
      child = spawn("bash", ["build.sh", "gui-build"], { cwd: tool.cwd });
    }
    let err = "";
    child.stderr.on("data", (chunk) => {
      err += chunk.toString();
      if (err.length > 4000) err = err.slice(-4000);
    });
    child.stdout.on("data", () => { /* keep the pipe drained */ });
    child.on("error", reject);
    child.on("exit", (code) => {
      if (code === 0 && fs.existsSync(tool.bin)) resolve();
      else reject(new Error(err.trim() || "编译失败"));
    });
  });
}

function startNative(tool) {
  let child;
  if (isWindows) {
    console.log("[native] wsl start:", tool.id);
    // 程序靠相对路径找场景/资源，所以先 cd 到工程目录再 exec。
    const extra = (tool.args || []).map(quoteShell).join(" ");
    const script = "cd " + quoteShell(toWslPath(tool.cwd)) + " && exec " + quoteShell(toWslPath(tool.bin)) +
      (extra ? " " + extra : "");
    child = spawn("wsl", ["--", "bash", "-lc", script], { stdio: ["ignore", "pipe", "pipe"] });
  } else {
    child = spawn(tool.bin, tool.args || [], { cwd: tool.cwd, stdio: ["ignore", "pipe", "pipe"] });
  }
  let output = "";
  const keep = (chunk) => {
    output += chunk.toString();
    if (output.length > 4000) output = output.slice(-4000);
  };
  if (child.stdout) child.stdout.on("data", keep);
  if (child.stderr) child.stderr.on("data", keep);
  nativeChildren.set(tool.id, child);
  child.on("exit", (code) => {
    if (nativeChildren.get(tool.id) === child) nativeChildren.delete(tool.id);
    const line = output.trim().split(/\r?\n/).filter(Boolean).pop();
    const failed = code !== 0 && code !== null;
    if (failed) console.log("[native] exit", tool.id, code, line || "");
    broadcast("native-status", {
      id: tool.id,
      state: "idle",
      message: failed ? (line || "进程已退出") : tool.intro
    });
  });
  child.on("error", (err) => {
    broadcast("native-status", {
      id: tool.id,
      state: "idle",
      message: err.message
    });
  });
  broadcast("native-status", {
    id: tool.id,
    state: "running",
    message: "调试窗口已打开"
  });
}

ipcMain.handle("get-profile", () => latestProfile);
ipcMain.handle("get-native-tools", () => nativeCatalog());
ipcMain.handle("launch-native", async (_event, id) => {
  const tool = nativeTools.find((item) => item.id === id);
  if (!tool) return { ok: false, message: "未知工具" };
  if (!toolAvailable(tool)) {
    return { ok: false, state: "unavailable", message: "源码目录缺失，无法构建" };
  }
  if (nativeState(tool.id) === "running") {
    return { ok: true, state: "running", message: "调试窗口已打开" };
  }
  try {
    if (!fs.existsSync(tool.bin)) {
      if (!canBuild(tool)) {
        return { ok: false, state: "unavailable", message: "没有可执行文件，也没有 build.sh" };
      }
      broadcast("native-status", { id: tool.id, state: "building", message: "正在编译…" });
      await compileNative(tool);
    }
    startNative(tool);
    return { ok: true, state: "running", message: "调试窗口已打开" };
  } catch (err) {
    const message = err && err.message ? err.message : "无法启动";
    broadcast("native-status", { id: tool.id, state: "idle", message: message });
    return { ok: false, state: "idle", message: message };
  }
});

function createWindow() {
  const win = new BrowserWindow({
    width: 1280,
    height: 840,
    show: true,
    title: "算法实验",
    backgroundColor: "#161616",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      nodeIntegration: false,
      contextIsolation: true,
      webSecurity: true
    }
  });

  win.webContents.setWindowOpenHandler(({ url }) => {
    try {
      const target = new URL(url);
      if (target.hostname === "127.0.0.1" && target.port === String(appPort)) {
        win.loadURL(url);
      }
    } catch (err) {
      /* ignore malformed urls */
    }
    return { action: "deny" };
  });

  // ready-to-show 偶尔不触发（窗口就一直隐着，看起来像没启动），再加一次兜底。
  win.once("ready-to-show", () => win.show());
  win.webContents.once("did-finish-load", () => {
    if (!win.isVisible()) win.show();
  });
  win.webContents.on("did-fail-load", (_event, code, desc, url) => {
    console.error("[hub] load failed", code, desc, url);
    if (!win.isVisible()) win.show();
  });

  win.loadURL("http://127.0.0.1:" + appPort + "/");
  return win;
}

// 只允许一个 Hub 实例。多个实例共用同一个 userData 目录时，后启动的那个
// 会建不出窗口，表现成"点了没反应 / 看不到实验"。
if (!app.requestSingleInstanceLock()) {
  app.exit(0);
}

app.on("second-instance", () => {
  for (const win of BrowserWindow.getAllWindows()) {
    if (win.isMinimized()) win.restore();
    win.show();
    win.focus();
  }
});

app.whenReady().then(async () => {
  // docsRoot 指向仓库根：网页实验可以直接引用自己目录下的图片与 wasm，
  // 不用为每个实验单独起服务。resolveUnder 已经挡住了路径穿越。
  server = createStaticServer({ docsRoot: repoRoot, launcherPath });
  appPort = await listen(server);
  const address = server.address();
  if (!address || address.address !== "127.0.0.1") {
    throw new Error("静态服务必须只监听 127.0.0.1");
  }
  console.log("ALGO_APP_URL http://127.0.0.1:" + appPort + "/");
  // 从 App 包或 npm start 启动都显示同一个名字与 Dock 图标。
  if (process.platform === "darwin" && app.dock) {
    app.setName("算法实验");
    const iconPath = path.join(__dirname, "AlgoLab.app", "Contents", "Resources", "AlgoLab.png");
    if (fs.existsSync(iconPath)) app.dock.setIcon(iconPath);
  }

  profiler = createProfiler({
    getAppMetrics: () => app.getAppMetrics(),
    getTools: runningTools
  });
  profiler.start((sample) => {
    latestProfile = sample;
    broadcast("profile-sample", sample);
  });
  createWindow();

  app.on("activate", () => {
    if (BrowserWindow.getAllWindows().length === 0) createWindow();
  });
}).catch((err) => {
  console.error(err);
  app.quit();
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

app.on("will-quit", () => {
  if (profiler) profiler.stop();
  for (const child of nativeChildren.values()) {
    if (child.exitCode === null) child.kill();
  }
  if (server) server.close();
});
