import { PageStub } from '@/components/PageStub';

export default function PhotoEssaysPage() {
  return (
    <PageStub
      title="Chấm bài tự luận qua ảnh chụp"
      description="Tải hàng loạt ảnh/PDF scan hoặc mở mã QR chụp trực tiếp từ điện thoại qua Wi-Fi LAN, gom trang, AI OCR tự khớp MSSV/họ tên và chấm hàng loạt theo Rubric."
      taskId="T15"
      routeHint="/photo-essays"
      endpoints={[
        'POST /api/v1/photo-batches',
        'POST /api/v1/photo-batches/{batch_id}/upload',
        'POST /api/v1/photo-batches/{batch_id}/qr-session',
        'POST /api/v1/photo-batches/{batch_id}/group',
        'POST /api/v1/photo-batches/{batch_id}/ocr-match',
        'POST /api/v1/photo-batches/{batch_id}/grade-ai',
      ]}
    />
  );
}
