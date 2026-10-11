import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { DigestFrame } from "./DigestFrame";
import { DigestSettings } from "./DigestSettings";

const preview = {
  from_address: "Ledgercross <digest@ledgercross.example>",
  to: "priya.nair@harborfresh.example",
  subject: "5 opportunities worth 45,200.00 USD/yr · 1 approval waiting",
  week: "2026-W39",
  html: "<!doctype html><html><body><b>Waiting on you</b></body></html>",
  text: "Subject: 5 opportunities",
};

describe("digest screen", () => {
  it("renders header fields and sandboxed frame", () => {
    render(<DigestFrame preview={preview} />);

    expect(screen.getByText("Ledgercross <digest@ledgercross.example>")).toBeInTheDocument();
    expect(screen.getByText("priya.nair@harborfresh.example")).toBeInTheDocument();
    expect(screen.getByText(preview.subject)).toBeInTheDocument();
    const frame = screen.getByTitle("Weekly digest preview");
    expect(frame.tagName).toBe("IFRAME");
    expect(frame).toHaveAttribute("sandbox", "allow-scripts");
    expect(frame).toHaveAttribute("srcdoc", preview.html);
    // The email HTML never enters the app DOM directly (only the frame's srcdoc holds it).
    expect(document.querySelector("b")).toBeNull();
  });

  it("toggle disabled when tenant digest off", () => {
    const onChange = vi.fn();
    render(
      <DigestSettings
        settings={{ digest_opt_out: false, tenant_digest_enabled: false, send_test_available: true }}
        isAdmin={false}
        onOptOut={onChange}
        onSendTest={vi.fn()}
        sendTestState={null}
      />,
    );

    expect(screen.getByLabelText(/opt out/i)).toBeDisabled();
    expect(
      screen.getByText("The digest is off for your whole workspace. An admin can turn it on in Setup."),
    ).toBeInTheDocument();
  });

  it("send test admin only", () => {
    const onSendTest = vi.fn();
    const { rerender } = render(
      <DigestSettings
        settings={{ digest_opt_out: false, tenant_digest_enabled: true, send_test_available: true }}
        isAdmin={false}
        onOptOut={vi.fn()}
        onSendTest={onSendTest}
        sendTestState={null}
      />,
    );
    expect(screen.queryByRole("button", { name: /send test to me/i })).toBeNull();

    rerender(
      <DigestSettings
        settings={{ digest_opt_out: false, tenant_digest_enabled: true, send_test_available: true }}
        isAdmin={true}
        onOptOut={vi.fn()}
        onSendTest={onSendTest}
        sendTestState={null}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /send test to me/i }));
    expect(onSendTest).toHaveBeenCalledTimes(1);

    const onOptOut = vi.fn();
    rerender(
      <DigestSettings
        settings={{ digest_opt_out: false, tenant_digest_enabled: true, send_test_available: true }}
        isAdmin={true}
        onOptOut={onOptOut}
        onSendTest={onSendTest}
        sendTestState="Sent to priya.nair@harborfresh.example"
      />,
    );
    fireEvent.click(screen.getByLabelText(/opt out/i));
    expect(onOptOut).toHaveBeenCalledWith(true);
    expect(screen.getByText("Sent to priya.nair@harborfresh.example")).toBeInTheDocument();

    rerender(
      <DigestSettings
        settings={{ digest_opt_out: false, tenant_digest_enabled: true, send_test_available: false }}
        isAdmin={true}
        onOptOut={vi.fn()}
        onSendTest={onSendTest}
        sendTestState={null}
      />,
    );
    expect(screen.getByRole("button", { name: /send test to me/i })).toBeDisabled();
    expect(screen.getByText("Email sending is not configured in this deployment")).toBeInTheDocument();
  });
});
