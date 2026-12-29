export function SampleBanner({ sticky = false }: { sticky?: boolean }) {
  return (
    <p role="note" className={sticky ? "sample-banner sticky" : "sample-banner"}>
      Dữ liệu mẫu, không phải kết quả thật
    </p>
  );
}
