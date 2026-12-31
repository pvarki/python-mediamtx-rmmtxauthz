import type { Credentials } from "@/model/stream-config";

declare class MediaMTXWebRTCPublisher {
  constructor(options: {
    url: string;
    user: string;
    pass: string;
    stream: MediaStream;
    videoCodec: string;
    videoBitrate: number;
    audioCodec: string;
    audioBitrate: number;
    audioVoice: boolean;
    onConnected: () => void;
    onError: (message: string) => void;
  });
  close(): void;
}

let helper: Promise<void> | undefined;

function loadPublisher(origin: string) {
  helper ??= new Promise<void>((resolve, reject) => {
    const script = document.createElement("script");
    script.src = `${origin}/publisher.js`;
    script.crossOrigin = "anonymous";
    // Pin MediaMTX 1.22.1's helper because it runs in the authenticated UI.
    script.integrity =
      "sha384-UwPK+fvzod9GCFN0INescAClXsSNMwdzkJ+K1js220c0Y5VJSZ7RxZQwYipBarP3"; // pragma: allowlist secret
    script.onload = () => resolve();
    script.onerror = () => {
      helper = undefined;
      script.remove();
      reject(new Error("Could not load MediaMTX publisher"));
    };
    document.head.append(script);
  });
  return helper;
}

export type PublishStatus =
  | "connecting"
  | "live"
  | "reconnecting"
  | "authError"
  | "publishError";

export function publishWebcam(
  domain: string,
  credentials: Credentials,
  stream: MediaStream,
  videoBitrate: number,
  setStatus: (status: PublishStatus) => void,
) {
  const origin = `https://${domain}:9889`;
  let closed = false;
  let publisher: MediaMTXWebRTCPublisher | undefined;
  void loadPublisher(origin)
    .then(() => {
      if (closed) return;
      publisher = new MediaMTXWebRTCPublisher({
        url: `${origin}/live/ipcam/${encodeURIComponent(credentials.username)}/webcam/whip`,
        user: credentials.username,
        pass: credentials.password,
        stream,
        videoCodec: "h264/90000",
        videoBitrate,
        audioCodec: "opus/48000",
        audioBitrate: 32,
        audioVoice: true,
        onConnected: () => setStatus("live"),
        onError: (message) => {
          // The helper automatically retries, even for rejected credentials.
          if (/bad status code 40[13]/.test(message)) {
            setStatus("authError");
          } else {
            setStatus("reconnecting");
          }
        },
      });
    })
    .catch(() => {
      if (!closed) setStatus("publishError");
    });

  return () => {
    closed = true;
    publisher?.close();
  };
}
