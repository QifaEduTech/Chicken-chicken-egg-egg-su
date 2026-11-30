"use strict";
const robotCameraLabels = {left:"机器人左相机", right:"机器人右相机"};

function playRobotCamera(video, side, taskId, onState) {
  if (!window.mpegts?.isSupported()) {
    onState("当前浏览器不支持实时流播放，请使用支持 H.264 的 Edge 或 Chrome", false);
    return () => {};
  }
  const url = "/api/camera-stream?" + new URLSearchParams({side, task:taskId});
  const player = mpegts.createPlayer({type:"flv", isLive:true, url}, {
    headers:{"X-Workstation":"local"}, enableStashBuffer:false, lazyLoad:false,
    autoCleanupSourceBuffer:true, liveBufferLatencyChasing:true
  });
  let timer, stopped=false, position=-1, lastFrame=performance.now(), playing=false;
  function stop() {
    if (stopped) return;
    stopped=true;
    clearInterval(timer);
    player.destroy();
  }
  function fail(message) {
    if (stopped) return;
    stop();
    onState(message, false);
  }
  onState("正在连接实时画面…", false);
  player.on(mpegts.Events.ERROR, () => fail("实时画面不可用，请核对机器人网络和原厂预览，再重连"));
  player.on(mpegts.Events.LOADING_COMPLETE, () => fail("相机流已结束，请重连"));
  try {
    video.muted=true;
    player.attachMediaElement(video);
    player.load();
    if (stopped) return stop;
    video.play().catch(() => fail("浏览器已阻止播放，请点击重连"));
    timer=setInterval(() => {
      if (!video.isConnected) {stop();return;}
      const now=performance.now();
      if (!video.paused && video.readyState >= 2 && video.videoWidth && video.currentTime !== position) {
        position=video.currentTime;
        lastFrame=now;
        if (!playing) {
          playing=true;
          onState(`实时画面 · ${video.videoWidth} × ${video.videoHeight}`, true);
        }
      } else if (now-lastFrame > (playing?3000:12000)) {
        fail(playing?"画面已中断，请重连":"等待画面超时，请检查原厂预览和流地址");
      }
    }, 250);
  } catch {
    fail("无法初始化实时画面，请重连");
  }
  return stop;
}
