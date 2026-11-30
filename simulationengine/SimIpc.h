#pragma once
/*****************************************************************//**
 * @file   SimIpc.h
 * @brief  此模块用于线程间通信
 * 
 * @author GuoTianyi
 * @date   2024.1.12
 *********************************************************************/

#define BOOST_UUID_FORCE_AUTO_LINK

#include <string>
#include <functional>
#include <boost/archive/binary_iarchive.hpp>
#include <boost/archive/binary_oarchive.hpp>


// 使用Boost的message_queue进行IPC
namespace SimIpc
{
#define DEF_SIMIPC_NUM 4
#define DEF_SIMIPC_SIZE 1024 * 512

	// void Callback(std::string peer_name, std::string msg, std::string addition); 发送者的名称, 消息字符串
	typedef std::function<void(std::string, std::string, std::string)> ipc_callback_t;

	class InterIpc
	{
	public:
		InterIpc() : InterIpc("") { }
		InterIpc(std::string msg_queue_name) { Initialize(msg_queue_name); }
		~InterIpc();

		/**
		 * @brief 获取自身的名称.
		 * @return 消息队列名字
		 */
		std::string GetSelfName();

		/**
		 * @brief 发送消息.
		 * @param peer_name 对端名称
		 * @param msg 要发送的消息
		 * @param addition 附加消息
		 */
		void SendMsg(std::string peer_name, std::string msg, std::string addition = "");

		/**
		 * @brief 注册接收消息的回调函数.
		 * @param cb_func Recv消息的Callback
		 */
		void RegisterCallback(ipc_callback_t cb_func);

	private:
		void Initialize(const std::string msg_queue_name);

		void InterRecvWrapperMessage();

	private:
		std::string m_mq_name;			//自身消息队列的名字
		ipc_callback_t m_ipc_callback;	//Recv回调函数

		struct MsgStruct
		{
			std::string peer_name;
			std::string msg;
			std::string addition;

			friend class boost::serialization::access;
			// 定义 serialize 函数以支持序列化
			template<class Archive>
			void serialize(Archive& ar, const unsigned int version) {
				ar& peer_name;
				ar& msg;
				ar& addition;
			}
		};
	};
}

