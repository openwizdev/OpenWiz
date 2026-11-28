fn synthetic_requests() {
    let _ = reqwest::blocking::get("https://example.invalid/synthetic/catalog");
    let _ = std::net::TcpStream::connect("synthetic.example.invalid:443");
}
