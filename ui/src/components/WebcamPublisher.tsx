import { useEffect, useRef, useState } from "react";
import { Mic, MicOff } from "lucide-react";
import { useTranslation } from "react-i18next";
import { PRODUCT_SHORTNAME } from "@/App";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { publishWebcam, type PublishStatus } from "@/lib/whip";
import type { Credentials } from "@/model/stream-config";

const quality = {
  "480p": { width: 854, height: 480, bitrate: 1000 },
  "720p": { width: 1280, height: 720, bitrate: 2500 },
  "1080p": { width: 1920, height: 1080, bitrate: 5000 },
};

type Status =
  | "idle"
  | "opening"
  | "preview"
  | "permissionError"
  | "deviceError"
  | PublishStatus;

function device(id: string) {
  return id === "default" ? {} : { deviceId: { exact: id } };
}

export function WebcamPublisher({
  credentials,
  domain,
}: {
  credentials: Credentials;
  domain: string;
}) {
  const { t } = useTranslation(PRODUCT_SHORTNAME);
  const video = useRef<HTMLVideoElement>(null);
  const [status, setStatus] = useState<Status>("idle");
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [camera, setCamera] = useState("default");
  const [microphone, setMicrophone] = useState("off");
  const [preset, setPreset] = useState<keyof typeof quality>("720p");
  const { width, height, bitrate } = quality[preset];
  const publishing =
    status === "connecting" || status === "live" || status === "reconnecting";
  const capturing = publishing || status === "opening" || status === "preview";

  useEffect(() => {
    if (!capturing) return;
    const preview = video.current!;
    let cancelled = false;
    let stream: MediaStream | undefined;
    const stop = () => setStatus("idle");
    const deviceLost = () => setStatus("deviceError");

    async function openCamera() {
      try {
        const media = await navigator.mediaDevices.getUserMedia({
          video: {
            ...device(camera),
            width: { ideal: width },
            height: { ideal: height },
          },
          audio: microphone !== "off" && device(microphone),
        });
        if (cancelled) {
          media.getTracks().forEach((track) => track.stop());
          return;
        }
        stream = media;
        media
          .getTracks()
          .forEach((track) => track.addEventListener("ended", deviceLost));
        preview.srcObject = media;
        setStatus("preview");
      } catch (error) {
        if (!cancelled) {
          setStatus(
            error instanceof DOMException && error.name === "NotAllowedError"
              ? "permissionError"
              : "deviceError",
          );
        }
        return;
      }
      // Some browsers allow capture but restrict device enumeration.
      const available = await navigator.mediaDevices
        .enumerateDevices()
        .catch(() => []);
      if (!cancelled) setDevices(available);
    }

    void openCamera();
    window.addEventListener("pagehide", stop);
    return () => {
      cancelled = true;
      window.removeEventListener("pagehide", stop);
      stream?.getTracks().forEach((track) => {
        track.removeEventListener("ended", deviceLost);
        track.stop();
      });
      preview.srcObject = null;
    };
  }, [capturing, camera, microphone, width, height]);

  useEffect(() => {
    if (!publishing) return;
    return publishWebcam(
      domain,
      credentials,
      video.current!.srcObject as MediaStream,
      bitrate,
      setStatus,
    );
  }, [publishing, domain, credentials, bitrate]);

  if (
    !window.isSecureContext ||
    !navigator.mediaDevices?.getUserMedia ||
    !window.RTCPeerConnection ||
    window.RTCRtpSender?.getCapabilities?.("video")?.codecs.some(
      (codec) => codec.mimeType.toLowerCase() === "video/h264",
    ) === false
  ) {
    return <p role="alert">{t("webcam.unsupported")}</p>;
  }

  function setting(
    label: string,
    value: string,
    update: (value: string) => void,
    options: [string, string][],
  ) {
    return (
      <div className="space-y-1.5">
        <Label>{label}</Label>
        <Select
          value={value}
          disabled={publishing || status === "opening"}
          onValueChange={(next) => {
            if (next === value) return;
            if (capturing) setStatus("opening");
            update(next);
          }}
        >
          <SelectTrigger aria-label={label} className="w-full min-w-0">
            <SelectValue />
          </SelectTrigger>
          <SelectContent>
            {options.map(([id, name]) => (
              <SelectItem key={id} value={id}>
                {name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
    );
  }

  function inputs(kind: MediaDeviceKind): [string, string][] {
    return devices
      .filter(
        (d) =>
          d.kind === kind && d.deviceId && d.deviceId !== "default" && d.label,
      )
      .map((d) => [d.deviceId, d.label]);
  }

  const cameras = inputs("videoinput");
  const MicIcon = microphone === "off" ? MicOff : Mic;
  return (
    <div className="space-y-4">
      {capturing && (
        <div className="relative aspect-video overflow-hidden rounded-lg bg-black">
          <video
            ref={video}
            className="w-full h-full object-contain"
            autoPlay
            muted
            playsInline
            aria-label={t("webcam.preview")}
          />
          <span
            role="status"
            className="absolute left-2 top-2 flex items-center gap-1.5 rounded bg-black/75 px-2 py-1 text-xs text-white"
          >
            {status === "live" && (
              <span className="size-2 rounded-full bg-red-500" />
            )}
            {t(`webcam.${status}`)}
            <MicIcon className="size-3.5" aria-hidden="true" />
            <span className="sr-only">
              {t(microphone === "off" ? "webcam.micOff" : "webcam.micOn")}
            </span>
          </span>
        </div>
      )}
      {!capturing && status !== "idle" && (
        <p role="alert" className="text-sm text-destructive">
          {t(`webcam.${status}`)}
        </p>
      )}
      {!publishing && (
        <>
          {cameras.length > 1 &&
            setting(t("webcam.camera"), camera, setCamera, [
              ["default", t("webcam.default")],
              ...cameras,
            ])}
          {setting(t("webcam.microphone"), microphone, setMicrophone, [
            ["off", t("webcam.off")],
            ["default", t("webcam.default")],
            ...inputs("audioinput"),
          ])}
          {setting(
            t("webcam.quality"),
            preset,
            (next) => setPreset(next as keyof typeof quality),
            Object.entries(quality).map(([name, config]) => [
              name,
              `${name} · ${config.bitrate} kbps`,
            ]),
          )}
        </>
      )}
      <p className="text-sm text-muted-foreground">
        {t(publishing ? "webcam.keepOpen" : "webcam.hint")}
      </p>
      <div className="flex gap-2">
        {capturing && (
          <Button
            className="flex-1"
            variant={publishing ? "destructive" : "outline"}
            onClick={() => setStatus("idle")}
          >
            {t("webcam.stop")}
          </Button>
        )}
        {!publishing && (
          <Button
            className="flex-1"
            disabled={status === "opening"}
            onClick={() => setStatus(capturing ? "connecting" : "opening")}
          >
            {t(capturing ? "streams.startBroadcasting" : "webcam.open")}
          </Button>
        )}
      </div>
    </div>
  );
}
