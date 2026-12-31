import { ArrowLeftRight } from "lucide-react";

export default function Brand({ className = "brand" }: { className?: string }) {
  return (
    <div className={className}>
      <i>
        <ArrowLeftRight />
      </i>
      A2A Exchange
    </div>
  );
}
