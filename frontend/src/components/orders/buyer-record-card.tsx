import { formatDate } from "@/lib/format";
import { ratingLine, type BuyerRecord } from "@/lib/orders";

const count = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

/** Helps a seller decide on a request. Shown to that seller only, while it waits. */
export function BuyerRecordCard({ record, name }: { record: BuyerRecord; name: string }) {
  return (
    <section
      aria-labelledby="buyer-heading"
      className="flex flex-col gap-1 rounded-md border border-border p-4 text-small"
    >
      <h2 id="buyer-heading" className="font-semibold">
        About {name}
      </h2>
      <p>{ratingLine(record.rating_average, record.rating_count)}</p>
      <p>{count(record.completed_orders, "completed purchase", "completed purchases")}</p>
      {record.backed_out > 0 ? (
        <p className="font-medium text-danger">
          Backed out of {count(record.backed_out, "accepted order", "accepted orders")}
        </p>
      ) : (
        <p>Never backed out of an accepted order</p>
      )}
      <p className="text-caption text-fg-muted">Joined {formatDate(record.member_since)}</p>
    </section>
  );
}
