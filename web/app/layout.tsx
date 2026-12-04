import type { Metadata } from "next";
import "./style.css";

export const metadata: Metadata = {
  title: "JobPilot AI | 채용 분석 워크스페이스",
  description: "공고와 프로필의 근거를 함께 확인하는 채용 분석 워크스페이스",
};
export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="ko">
      <body>{children}</body>
    </html>
  );
}
