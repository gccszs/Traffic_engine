#include "SimIpc.h"

#include <iostream>
#include <thread>

#include <boost/interprocess/ipc/message_queue.hpp>
#include <boost/uuid/uuid.hpp>
#include <boost/uuid/uuid_generators.hpp>
#include <boost/uuid/uuid_io.hpp>

#include "BLog.h"
#include "Utils.h"

namespace bipc = boost::interprocess;

namespace SimIpc
{
	InterIpc::~InterIpc()
	{
		if (!bipc::message_queue::remove(m_mq_name.c_str()))
		{
			LOG_ERROR("Remove message queue error");
		}
	}

	std::string InterIpc::GetSelfName()
	{
		return m_mq_name;
	}

	void InterIpc::SendMsg(std::string peer_name, std::string msg, std::string addition)
	{
		if (peer_name.empty()) return;

		try
		{
			bipc::message_queue mq(bipc::open_only, peer_name.c_str());

			//序列化消息
			MsgStruct msg_s;
			msg_s.peer_name = this->GetSelfName();
			msg_s.msg = msg;
			msg_s.addition = addition;
			
			std::ostringstream binary_sstream;
			boost::archive::binary_oarchive binary_oa(binary_sstream);
			binary_oa << msg_s;

			std::string send_buf = binary_sstream.str();
			mq.send(send_buf.data(), send_buf.size(), 0);
		}
		catch (bipc::interprocess_exception const& ipe)
		{
			LOG_ERROR("[!] Open Message Queue Error: #" << ipe.get_error_code() << ", " << ipe.what());
			return;
		}
	}

	void InterIpc::RegisterCallback(SimIpc::ipc_callback_t cb_func)
	{
		m_ipc_callback = cb_func;
	}

	void InterIpc::Initialize(const std::string msg_queue_name)
	{
		if (msg_queue_name.empty())
		{
			// 使用UUID当作message queue的名字
			boost::uuids::random_generator uuid_generator;
			boost::uuids::uuid uuid1 = uuid_generator();
			std::string uuid_name = "SimIpc." + boost::uuids::to_string(uuid1);
			m_mq_name = uuid_name;
		}
		else
		{
			m_mq_name = msg_queue_name;
		}

		// 创建接收消息的线程
		std::thread t_recv(std::bind(&InterIpc::InterRecvWrapperMessage, this));
		SimUtils::SetThreadName((uint64_t)t_recv.native_handle(), "InRecv" + m_mq_name);
		t_recv.detach();
	}

	void InterIpc::InterRecvWrapperMessage()
	{
		try
		{
			// 为防止之前创建的没有关闭 先删除一次
			bipc::message_queue::remove(m_mq_name.c_str());

			// 创建消息队列 默认8 1KB
			bipc::message_queue mq(bipc::create_only, m_mq_name.c_str(), DEF_SIMIPC_NUM, DEF_SIMIPC_SIZE);

			unsigned int priority;
			bipc::message_queue::size_type recvd_size;
			uint8_t recv_buf[DEF_SIMIPC_SIZE] = { 0 };
			while (true)
			{
				mq.receive(recv_buf, DEF_SIMIPC_SIZE, recvd_size, priority);

				//反序列化
				std::string recv_buf_str((char*)recv_buf, recvd_size);
				std::istringstream binary_sstream(recv_buf_str);
				boost::archive::binary_iarchive ar(binary_sstream);
				
				MsgStruct msg_s;
				ar >> msg_s;

				if (m_ipc_callback)
				{
					std::thread t_cb(std::bind(m_ipc_callback, msg_s.peer_name, msg_s.msg, msg_s.addition));
					SimUtils::SetThreadName((uint64_t)t_cb.native_handle(), "InCb" + m_mq_name);
					t_cb.detach();
				}
			}
		}
		catch (bipc::interprocess_exception const& ipe)
		{
			LOG_ERROR("Create Message Queue Error: #" << ipe.get_error_code() << ", " << ipe.what());
			return;
		}
	}

}
