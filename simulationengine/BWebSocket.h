#pragma once
#include <boost/asio.hpp>
#include <boost/beast.hpp>
#include <atomic>
#include <condition_variable>
#include <deque>
#include <functional>
#include <mutex>
#include <string>
#include <thread>

// One I/O thread owns all Beast operations. Public methods only exchange messages.
class BWebSocket {
public:
    BWebSocket(const std::string& host, const std::string& port, const std::string& url)
        : host_(host), port_(port), ws_url_(url), ws_(io_context_) {}
    ~BWebSocket() { close(); }
    BWebSocket(const BWebSocket&) = delete;
    BWebSocket& operator=(const BWebSocket&) = delete;
    bool connect();
    void async_run();
    void send_text(const std::string& message);
    std::string receive_text();
    void async_receive_text(std::function<void(const std::string&)> callback);
    bool close();
private:
    void read_next();
    void write_next();
    void fail();
    std::string host_, port_, ws_url_;
    boost::asio::io_context io_context_;
    boost::beast::websocket::stream<boost::asio::ip::tcp::socket> ws_;
    boost::beast::flat_buffer read_buffer_;
    std::thread io_thread_;
    std::atomic<bool> connected_{false};
    std::atomic<size_t> pending_bytes_{0}, pending_messages_{0};
    std::mutex inbox_mutex_;
    std::condition_variable inbox_ready_;
    std::deque<std::string> inbox_, outbox_;
    std::function<void(const std::string&)> callback_;
    static constexpr size_t max_messages_ = 1024;
    static constexpr size_t max_message_bytes_ = 4 * 1024 * 1024;
};
