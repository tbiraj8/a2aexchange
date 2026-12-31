import { useEffect, useState } from "react";
import { Clock3 } from "lucide-react";

export default function SessionWarning({ expires }: { expires: number }) {
  const [warningFor, setWarningFor] = useState<number>();
  useEffect(() => {
    const timer = window.setTimeout(
      () => setWarningFor(expires),
      Math.max(0, expires * 1000 - Date.now() - 120000),
    );
    return () => window.clearTimeout(timer);
  }, [expires]);
  return warningFor === expires ? (
    <div className="op-warning" role="status">
      <Clock3 />
      Your session ends at {new Date(expires * 1000).toLocaleTimeString()}.
      Unsaved changes will be lost.
    </div>
  ) : null;
}
