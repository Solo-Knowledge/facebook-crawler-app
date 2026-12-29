import { Table } from "../../components/Table";
import { Pending } from "../../pending/Pending";
import { SAMPLE_UPCOMING } from "../../pending/samples";

export function Upcoming() {
  return (
    <>
      <h2>Sắp tới</h2>
      <Pending feature="upcoming" sample="card">
        <Table
          label="Lượt chạy sắp tới"
          head={
            <>
              <th>Nhóm</th>
              <th>Việc</th>
              <th>Giờ</th>
              <th>Thao tác</th>
            </>
          }
        >
          {SAMPLE_UPCOMING.map((item) => (
            <tr key={item.group}>
              <td>{item.group}</td>
              <td>{item.kind}</td>
              <td>{item.at}</td>
              <td>
                <button type="button">Chạy ngay</button>
              </td>
            </tr>
          ))}
        </Table>
      </Pending>
    </>
  );
}
