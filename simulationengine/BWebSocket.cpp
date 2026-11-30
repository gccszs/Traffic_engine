#include "BWebSocket.h"
#include "BLog.h"
namespace asio = boost::asio;
namespace beast = boost::beast;
using tcp = asio::ip::tcp;

bool BWebSocket::connect() {
    if (connected_ || io_thread_.joinable()) return false;
    try {
        tcp::resolver resolver(io_context_);
        asio::connect(ws_.next_layer(), resolver.resolve(host_, port_));
        ws_.handshake(host_, ws_url_);
        ws_.text(true);
        ws_.read_message_max(max_message_bytes_);
        connected_ = true;
        read_next();
        io_thread_ = std::thread([this] {
            try { io_context_.run(); }
            catch (const std::exception& e) {
                LOG_ERROR("WebSocket I/O error: " << e.what());
                fail();
            }
        });
        return true;
    } catch (const std::exception& e) {
        LOG_ERROR("WebSocket connect error: " << e.what());
        fail();
        return false;
    }
}
void BWebSocket::fail() {
    { std::lock_guard<std::mutex> lock(inbox_mutex_); connected_ = false; }
    inbox_ready_.notify_all();
    boost::system::error_code ec;
    ws_.next_layer().cancel(ec);
    ws_.next_layer().shutdown(tcp::socket::shutdown_both, ec);
    ws_.next_layer().close(ec);
}
void BWebSocket::read_next() {
    ws_.async_read(read_buffer_, [this](boost::system::error_code ec, size_t) {
        if (ec) { fail(); return; }
        std::string message = beast::buffers_to_string(read_buffer_.data());
        read_buffer_.consume(read_buffer_.size());
        if (message.empty()) { if (connected_) read_next(); return; }
        if (callback_) {
            try { callback_(message); }
            catch (const std::exception& e) { LOG_ERROR("WebSocket callback: " << e.what()); }
        } else {
            bool overflow = false;
            { std::lock_guard<std::mutex> lock(inbox_mutex_);
              overflow = inbox_.size() >= max_messages_;
              if (!overflow) inbox_.push_back(std::move(message)); }
            if (overflow) { LOG_ERROR("WebSocket inbox overflow"); fail(); return; }
            inbox_ready_.notify_one();
        }
        if (connected_) read_next();
    });
}
void BWebSocket::send_text(const std::string& message) {
    if (!connected_) return;
    if (message.size() > max_message_bytes_) { LOG_ERROR("WebSocket message too large"); return; }
    auto bytes = pending_bytes_.fetch_add(message.size()) + message.size();
    auto count = pending_messages_.fetch_add(1) + 1;
    if (bytes > 16 * 1024 * 1024 || count > max_messages_) {
        pending_bytes_ -= message.size();
        --pending_messages_;
        if (connected_.exchange(false)) {
            LOG_ERROR("WebSocket pending send limit exceeded");
            asio::post(io_context_, [this] { fail(); });
        }
        return;
    }
    asio::post(io_context_, [this, message] {
        if (!connected_) { pending_bytes_ -= message.size(); --pending_messages_; return; }
        if (outbox_.size() >= max_messages_) { LOG_ERROR("WebSocket outbox overflow"); fail(); return; }
        bool idle = outbox_.empty();
        outbox_.push_back(message);
        if (idle) write_next();
    });
}
void BWebSocket::write_next() {
    ws_.async_write(asio::buffer(outbox_.front()), [this](boost::system::error_code ec, size_t) {
        if (ec) { fail(); return; }
        pending_bytes_ -= outbox_.front().size();
        --pending_messages_;
        outbox_.pop_front();
        if (!outbox_.empty() && connected_) write_next();
    });
}
std::string BWebSocket::receive_text() {
    std::unique_lock<std::mutex> lock(inbox_mutex_);
    inbox_ready_.wait(lock, [this] { return !inbox_.empty() || !connected_; });
    if (inbox_.empty()) return {};
    auto message = std::move(inbox_.front());
    inbox_.pop_front();
    return message;
}
void BWebSocket::async_receive_text(std::function<void(const std::string&)> callback) {
    asio::post(io_context_, [this, callback] { callback_ = callback; });
}
void BWebSocket::async_run() { /* connect() owns the I/O thread. */ }
bool BWebSocket::close() {
    if (io_thread_.joinable()) {
        asio::post(io_context_, [this] { fail(); });
        if (io_thread_.get_id() != std::this_thread::get_id()) io_thread_.join();
    } else { fail(); }
    return true;
}
