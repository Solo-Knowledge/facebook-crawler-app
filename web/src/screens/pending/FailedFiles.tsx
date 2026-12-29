import { Table } from "../../components/Table";
import { Pending } from "../../pending/Pending";
import { SAMPLE_FAILED_FILES } from "../../pending/samples";

export function FailedFiles() {
  return (
    <>
      <h2>File lỗi</h2>
      <Pending feature="failed-files" sample="card">
        <div className="actions left">
          <button type="button">Thử lại tất cả</button>
        </div>
        <Table
          label="File bị lỗi"
          head={
            <>
              <th>Nhóm</th>
              <th>File</th>
              <th>Lý do</th>
              <th>Số lần thử</th>
              <th>Thao tác</th>
            </>
          }
        >
          {SAMPLE_FAILED_FILES.map((item) => (
            <tr key={item.file}>
              <td>{item.group}</td>
              <td>{item.file}</td>
              <td>{item.reason}</td>
              <td>{item.tries}</td>
              <td>
                <button type="button">Thử lại</button>
              </td>
            </tr>
          ))}
        </Table>
      </Pending>
    </>
  );
}
