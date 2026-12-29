/** Stands in for a screen that is not built yet. */
export function Soon({ title }: { title: string }) {
  return (
    <section>
      <h1>{title}</h1>
      <p className="empty">Màn hình này chưa có trong bản này.</p>
    </section>
  );
}
