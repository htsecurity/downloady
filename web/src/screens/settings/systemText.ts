/** Install command for ffmpeg matching the server OS (SystemInfo.platform). */
export function ffmpegInstallCommand(platform: string): string {
  const os = platform.toLowerCase();
  if (os.includes("darwin") || os.includes("mac")) return "brew install ffmpeg";
  if (os.includes("win")) return "winget install Gyan.FFmpeg";
  return "sudo apt install ffmpeg";
}
